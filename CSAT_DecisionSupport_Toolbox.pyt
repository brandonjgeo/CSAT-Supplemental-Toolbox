# -*- coding: utf-8 -*-
"""
============================================================================
 CSAT SUPPLEMENTAL DECISION-SUPPORT TOOLBOX (Python Toolbox / .pyt)
 USACE SPN District - Water Resources / O&M Decision Support

 PURPOSE:
   A strict "one-way" supplemental GUI toolbox for non-coding staff that
   consumes standard CSAT v2.6.4 GeoTIFF outputs (Last Surveys & Shoaling
   Rates) inside ArcGIS Pro for visual QA, "what-if" dredge date projections,
   fresh .XYZ survey overlays, and custom sub-reach/hotspot volume summaries.

   This toolbox NEVER modifies CSAT .nc files or configuration tables.
   Hovering over any (i) icon in ArcGIS Pro displays full parameter help.

 TOOLS INCLUDED:
   1 - Update Current Surface from New .XYZ Survey (Optional)
   2 - Project Future Bathymetry (What-If Dredge Date)
   3 - Custom Polygon Volume & Decision Summary

 REQUIREMENTS: ArcGIS Pro 3.x with Spatial Analyst (and 3D Analyst for Tool 1).
============================================================================
"""

import os
import csv
import glob
import xml.sax.saxutils as _sax
import arcpy
from arcpy.sa import Raster, Con, IsNull, SetNull, ZonalStatisticsAsTable


# ---------------------------------------------------------------------------
# Shared Helpers & Automatic (i) Hover Tooltip XML Generator
# ---------------------------------------------------------------------------

def msg(text=""):
    arcpy.AddMessage(str(text))


def warn(text):
    arcpy.AddWarning(str(text))


def banner(title):
    msg("")
    msg("=" * 72)
    msg("  " + title)
    msg("=" * 72)


def ensure_dir(path):
    if path and not os.path.isdir(path):
        os.makedirs(path, exist_ok=True)
    return path


def make_param(displayName, name, datatype, parameterType="Required",
               direction="Input", multiValue=False, default=None,
               help_text=""):
    """Create an arcpy.Parameter and attach (i) hover help text."""
    p = arcpy.Parameter(
        displayName=displayName,
        name=name,
        datatype=datatype,
        parameterType=parameterType,
        direction=direction,
        multiValue=multiValue
    )
    if default is not None:
        p.value = default
    p._help_text = help_text
    return p


def _write_tool_xml(pyt_path, tool_instance):
    """Auto-generate clean ArcGIS Pro .pyt.xml sidecar files using plain text
    (no HTML <DIV>/<P> wrappers or angle brackets) so (i) hover tooltips
    render cleanly on every parameter."""
    tool_cls_name = tool_instance.__class__.__name__
    xml_path = f"{os.path.splitext(pyt_path)[0]}.{tool_cls_name}.pyt.xml"
    params_xml = []
    for p in tool_instance.getParameterInfo():
        raw_help = (getattr(p, "_help_text", "") or p.displayName).replace("<", "[").replace(">", "]")
        htxt = _sax.escape(raw_help)
        dname = _sax.escape(p.displayName.replace("<", "[").replace(">", "]"))
        params_xml.append(
            f'      <param name="{p.name}" displayname="{dname}" '
            f'type="{p.parameterType}" direction="{p.direction}">\n'
            f'        <dialogReference>{htxt}</dialogReference>\n'
            f'      </param>'
        )
    summary_escaped = _sax.escape(tool_instance.description.replace("<", "[").replace(">", "]"))
    label_escaped = _sax.escape(tool_instance.label.replace("<", "[").replace(">", "]"))
    xml_content = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<metadata xml:lang="en">\n'
        '  <tool name="' + tool_cls_name + '" displayname="' + label_escaped + '" toolboxalias="csat_supplemental">\n'
        '    <summary>' + summary_escaped + '</summary>\n'
        '    <parameters>\n' + "\n".join(params_xml) + '\n    </parameters>\n'
        '  </tool>\n'
        '</metadata>\n'
    )
    try:
        with open(xml_path, "w", encoding="utf-8") as f:
            f.write(xml_content)
    except OSError:
        pass


def check_licenses(need_3d=False, need_sa=False):
    if need_3d:
        if arcpy.CheckExtension("3D") != "Available":
            raise arcpy.ExecuteError(
                "3D Analyst license is required for TIN gridding. "
                "Enable it under Project > Licensing.")
        arcpy.CheckOutExtension("3D")
    if need_sa:
        if arcpy.CheckExtension("Spatial") != "Available":
            raise arcpy.ExecuteError(
                "Spatial Analyst license is required. "
                "Enable it under Project > Licensing.")
        arcpy.CheckOutExtension("Spatial")


def get_raster_stats(ras_path):
    """Return (min, max, mean) floats for a raster, calculating stats first if needed."""
    try:
        arcpy.management.CalculateStatistics(ras_path)
    except Exception:
        pass
    try:
        rmin = float(arcpy.management.GetRasterProperties(ras_path, "MINIMUM")[0])
        rmax = float(arcpy.management.GetRasterProperties(ras_path, "MAXIMUM")[0])
        rmean = float(arcpy.management.GetRasterProperties(ras_path, "MEAN")[0])
        return rmin, rmax, rmean
    except Exception:
        # Fallback to NumPy array check (handles cases where stats sidecar fails or raster is all NoData)
        try:
            import numpy as np
            arr = arcpy.RasterToNumPyArray(ras_path, nodata_to_value=np.nan).astype(float)
            valid = arr[~np.isnan(arr) & (arr > -9000) & (arr < 9000)]
            if valid.size == 0:
                return None, None, None
            return float(np.min(valid)), float(np.max(valid)), float(np.mean(valid))
        except Exception:
            return None, None, None


def clean_csat_nodata(ras_obj):
    """Mask out CSAT's -9999 / +9999 placeholder values if not already NoData."""
    return SetNull((ras_obj <= -9000) | (ras_obj >= 9000), ras_obj)


def is_in_gdb(path):
    """Return True if path resides inside a File Geodatabase (.gdb)."""
    norm = os.path.normpath(path)
    parts = norm.split(os.sep)
    return any(p.lower().endswith(".gdb") for p in parts[:-1])


def prepare_raster_output_path(out_path):
    """Normalize output raster path for either a File Geodatabase (.gdb) or folder (.tif).
    Prevents ERROR 010240 ('Could not save raster dataset to *.tif with output format FGDBR')."""
    out_path = out_path.strip().strip("'").strip('"')
    if is_in_gdb(out_path):
        # Inside a .gdb: strip any file extension like .tif and sanitize name
        parent = os.path.dirname(out_path)
        base = os.path.basename(out_path)
        if base.lower().endswith(".tif") or base.lower().endswith(".tiff"):
            base = os.path.splitext(base)[0]
        base = arcpy.ValidateTableName(base, parent)
        return os.path.join(parent, base)
    else:
        if not out_path.lower().endswith(".tif"):
            out_path = os.path.splitext(out_path)[0] + ".tif"
        ensure_dir(os.path.dirname(out_path))
        return out_path


def save_raster_safe(ras_obj, raw_out_path):
    """Save a Spatial Analyst Raster object safely to either a .gdb or a .tif file.
    If saved inside a .gdb, also exports a companion .tif in the folder next to the .gdb."""
    target_path = prepare_raster_output_path(raw_out_path)
    if arcpy.Exists(target_path):
        try:
            arcpy.management.Delete(target_path)
        except Exception:
            pass
    try:
        ras_obj.save(target_path)
    except Exception:
        arcpy.management.CopyRaster(ras_obj, target_path)

    # If the user left ArcGIS Pro's default .gdb path, also write a standalone .tif next to the .gdb
    if is_in_gdb(target_path):
        try:
            gdb_dir = os.path.dirname(target_path)
            parent_folder = os.path.dirname(gdb_dir)
            tif_copy = os.path.join(parent_folder, os.path.basename(target_path) + ".tif")
            arcpy.management.CopyRaster(target_path, tif_copy)
            msg(f"Also exported standalone GeoTIFF copy: {tif_copy}")
        except Exception:
            pass
    return target_path


def prepare_csv_output_path(out_csv):
    """Ensure CSV output is saved in a normal folder (not inside a .gdb directory)."""
    out_csv = out_csv.strip().strip("'").strip('"')
    if is_in_gdb(out_csv):
        gdb_dir = os.path.dirname(out_csv)
        parent_folder = os.path.dirname(gdb_dir)
        out_csv = os.path.join(parent_folder, os.path.basename(out_csv))
    if not out_csv.lower().endswith(".csv"):
        out_csv = os.path.splitext(out_csv)[0] + ".csv"
    ensure_dir(os.path.dirname(out_csv))
    return out_csv


# ---------------------------------------------------------------------------
# Toolbox Definition
# ---------------------------------------------------------------------------

class Toolbox(object):
    def __init__(self):
        self.label = "CSAT Supplemental Decision Support"
        self.alias = "csat_supplemental"
        self.description = (
            "Read-only decision-support tools that consume CSAT GeoTIFF outputs "
            "for local .XYZ survey updates, what-if dredge date projections, "
            "and custom polygon volume summaries."
        )
        self.tools = [
            IngestNewXYZSurvey,
            ProjectCSATBathymetry,
            CustomVolumeAndSummary,
        ]
        # Auto-create .pyt.xml files so (i) hover icons always appear cleanly in ArcGIS Pro
        try:
            pyt_file = os.path.abspath(__file__)
            for t_cls in self.tools:
                _write_tool_xml(pyt_file, t_cls())
        except Exception:
            pass


# ---------------------------------------------------------------------------
# TOOL 1: Ingest New .XYZ Survey to CSAT Grid
# ---------------------------------------------------------------------------

class IngestNewXYZSurvey(object):
    def __init__(self):
        self.label = "1 - Update Current Surface from New .XYZ Survey (Optional)"
        self.description = (
            "Converts one or more brand-new raw .XYZ survey files (not yet "
            "included in ERDC's CSAT NetCDF package) into a 10-ft GeoTIFF "
            "surface snapped directly to your CSAT reach grid. Automatically "
            "matches CSAT's negative-elevation convention (ft MLLW) and "
            "optionally fills unsurveyed areas with CSAT's Last Survey raster.")
        self.canRunInBackground = False

    def getParameterInfo(self):
        xyz_files = make_param(
            displayName="Input New .XYZ Survey File(s)",
            name="xyz_files", datatype="DEFile",
            parameterType="Required", direction="Input", multiValue=True,
            help_text=(
                "Select one or more raw ASCII .XYZ hydrographic survey files "
                "(space, tab, or comma delimited X, Y, Z coordinates). If you "
                "select multiple partial surveys from a multi-day survey event, "
                "they will be combined into a single composite TIN surface."
            )
        )
        xyz_files.filter.list = ["XYZ", "xyz", "TXT", "txt", "CSV", "csv"]

        csat_template = make_param(
            displayName="CSAT Reference Raster (Last Survey or Shoaling Rate .tif)",
            name="csat_template", datatype="DERasterDataset",
            parameterType="Required", direction="Input",
            help_text=(
                "Select any existing CSAT output GeoTIFF for this reach (either "
                "from 'Last Surveys\\[Reach].tif' or 'Shoaling Rates\\[Reach].tif'). "
                "The tool reads the State Plane coordinate system, 10-ft cell size, "
                "and pixel alignment from this raster so your new .XYZ surface "
                "aligns pixel-for-pixel with CSAT."
            )
        )

        xyz_sign = make_param(
            displayName="Input .XYZ Z-Value Convention",
            name="xyz_sign", datatype="GPString",
            parameterType="Required", direction="Input",
            default="Auto-detect (convert positive depths to CSAT negative elevations)",
            help_text=(
                "CSAT stores channel bottoms as NEGATIVE elevations (e.g., -37.0 ft MLLW), "
                "whereas raw eHydro/HYPACK .XYZ files often store POSITIVE depths (+37.0 ft). "
                "'Auto-detect' checks the average Z value of your .XYZ file and automatically "
                "multiplies positive depths by -1 so the output raster matches CSAT."
            )
        )
        xyz_sign.filter.type = "ValueList"
        xyz_sign.filter.list = [
            "Auto-detect (convert positive depths to CSAT negative elevations)",
            "Positive Depths (e.g. +37.0 to negative elevation)",
            "Negative Elevations (already matches CSAT, e.g. -37.0)",
        ]

        max_edge = make_param(
            displayName="TIN Max Triangle Edge Length (ft)",
            name="max_edge", datatype="GPDouble",
            parameterType="Required", direction="Input", default=250.0,
            help_text=(
                "Maximum allowed triangle edge length (in feet) when interpolating "
                "between .XYZ survey points (CSAT User Guide Section 5.3).\n"
                "- Singlebeam cross-section surveys (e.g. 100-200 ft line spacing): Use 200-300 ft (default = 250 ft).\n"
                "- High-density Multibeam surveys: Use 20-50 ft.\n"
                "- Enter 0 to skip edge delineation entirely.\n"
                "If set smaller than the survey line spacing, the tool automatically "
                "recovers so triangles between transects are not completely deleted."
            )
        )

        fill_gaps = make_param(
            displayName="Fill Unsurveyed Gaps Using CSAT Last Survey Raster?",
            name="fill_gaps", datatype="GPBoolean",
            parameterType="Optional", direction="Input", default=False,
            help_text=(
                "Check this box if your new .XYZ survey only covers part of the reach "
                "and you want any missing pixels filled in with elevations from CSAT's "
                "'Last Surveys\\[Reach].tif' raster. Leave unchecked to output only "
                "the footprint covered by your new .XYZ file(s)."
            )
        )

        csat_last_z = make_param(
            displayName="CSAT Last Survey Raster (Used Only If Filling Gaps)",
            name="csat_last_z", datatype="DERasterDataset",
            parameterType="Optional", direction="Input",
            help_text=(
                "Select CSAT's 'Last Surveys\\[Reach].tif' file. Wherever your new "
                ".XYZ survey has NoData gaps, the tool will patch those cells with "
                "the elevation from this CSAT Last Survey raster."
            )
        )

        out_raster = make_param(
            displayName="Output CSAT-Aligned Current Surface (.tif)",
            name="out_raster", datatype="DERasterDataset",
            parameterType="Required", direction="Output",
            help_text=(
                "Output file path for the newly gridded current bathymetry GeoTIFF "
                "(e.g., '...\\Current_Bathy_20261022.tif'). Pass this raster into "
                "Tool 2 ('Project Future Bathymetry') as your updated starting surface."
            )
        )

        return [xyz_files, csat_template, xyz_sign, max_edge,
                fill_gaps, csat_last_z, out_raster]

    def isLicensed(self):
        return True

    def updateParameters(self, parameters):
        parameters[5].enabled = bool(parameters[4].value)
        return

    def updateMessages(self, parameters):
        if parameters[3].value is not None and float(parameters[3].value) < 0:
            parameters[3].setErrorMessage("Max edge length cannot be negative.")
        if parameters[4].value and not parameters[5].value:
            parameters[5].setErrorMessage(
                "Select the CSAT Last Survey .tif to fill unsurveyed gaps.")
        return

    def execute(self, parameters, messages):
        xyz_list = [p.strip("'") for p in parameters[0].valueAsText.split(";")]
        template_ras = parameters[1].valueAsText
        sign_mode = parameters[2].valueAsText
        max_edge = float(parameters[3].value)
        fill_gaps = bool(parameters[4].value)
        last_z_ras = parameters[5].valueAsText
        out_tif = parameters[6].valueAsText

        check_licenses(need_3d=True, need_sa=True)
        arcpy.env.overwriteOutput = True

        banner("TOOL 1 - INGEST NEW .XYZ SURVEY TO CSAT GRID")
        desc = arcpy.Describe(template_ras)
        sr = desc.spatialReference
        cell_size = float(desc.meanCellWidth)
        msg(f"CSAT Template : {os.path.basename(template_ras)}")
        msg(f"Projection    : {sr.name} (Cell Size: {cell_size} ft)")

        scratch_gdb = arcpy.env.scratchGDB
        merged_pts = os.path.join(scratch_gdb, "csat_new_xyz_pts")
        temp_tin = os.path.join(arcpy.env.scratchFolder, "csat_temp_tin")
        raw_tin_tif = os.path.join(arcpy.env.scratchFolder, "csat_raw_tin.tif")

        for item in (merged_pts, temp_tin, raw_tin_tif):
            if arcpy.Exists(item):
                arcpy.management.Delete(item)

        msg(f"Reading {len(xyz_list)} .XYZ file(s) into 3D points...")
        arcpy.ddd.ASCII3DToFeatureClass(
            input=xyz_list,
            in_file_type="XYZ",
            out_feature_class=merged_pts,
            out_geometry_type="POINT",
            input_coordinate_system=sr
        )

        # Inspect point extent vs template raster extent to verify reach alignment
        try:
            pt_desc = arcpy.Describe(merged_pts)
            pt_ext = pt_desc.extent
            ras_ext = desc.extent
            overlaps = not (pt_ext.XMax < ras_ext.XMin or pt_ext.XMin > ras_ext.XMax or
                            pt_ext.YMax < ras_ext.YMin or pt_ext.YMin > ras_ext.YMax)
            if not overlaps:
                # Scan sibling .tif files in the same folder to suggest the matching reach
                matching_tifs = []
                try:
                    import glob as _glob
                    tpl_dir = os.path.dirname(template_ras)
                    for cand in sorted(_glob.glob(os.path.join(tpl_dir, "*.tif"))):
                        cext = arcpy.Describe(cand).extent
                        if not (pt_ext.XMax < cext.XMin or pt_ext.XMin > cext.XMax or
                                pt_ext.YMax < cext.YMin or pt_ext.YMin > cext.YMax):
                            matching_tifs.append(os.path.basename(cand))
                except Exception:
                    pass
                hint = (
                    f" Matching reach GeoTIFF(s) in that folder: {', '.join(matching_tifs)}."
                    if matching_tifs else " Ensure you selected the correct reach GeoTIFF."
                )
                warn(
                    f"Warning: Survey points [X: {pt_ext.XMin:.0f} to {pt_ext.XMax:.0f}, "
                    f"Y: {pt_ext.YMin:.0f} to {pt_ext.YMax:.0f}] do not overlap the chosen "
                    f"template extent [{ras_ext.XMin:.0f} to {ras_ext.XMax:.0f}, "
                    f"{ras_ext.YMin:.0f} to {ras_ext.YMax:.0f}].{hint}"
                )
        except Exception:
            pass

        def build_and_rasterize(edge_len):
            if arcpy.Exists(temp_tin):
                arcpy.management.Delete(temp_tin)
            if arcpy.Exists(raw_tin_tif):
                arcpy.management.Delete(raw_tin_tif)

            msg("Building TIN surface...")
            arcpy.ddd.CreateTin(
                out_tin=temp_tin,
                spatial_reference=sr,
                in_features=[[merged_pts, "Shape.Z", "Mass_Points", "<None>"]]
            )

            if edge_len and edge_len > 0:
                msg(f"Delineating TIN data area (max triangle edge = {edge_len} ft)...")
                arcpy.ddd.DelineateTinDataArea(
                    in_tin=temp_tin,
                    max_edge_length=edge_len,
                    method="ALL"
                )

            msg("Rasterizing TIN snapped to CSAT grid...")
            with arcpy.EnvManager(snapRaster=template_ras, cellSize=cell_size,
                                  outputCoordinateSystem=sr):
                arcpy.ddd.TinRaster(
                    in_tin=temp_tin,
                    out_raster=raw_tin_tif,
                    data_type="FLOAT",
                    method="LINEAR",
                    sample_distance=f"CELLSIZE {cell_size}",
                    z_factor=1
                )
            return get_raster_stats(raw_tin_tif)

        rmin, rmax, rmean = build_and_rasterize(max_edge)

        # Automatic recovery if max_edge was too small for survey transect spacing (e.g. 20 ft on 100 ft lines)
        if rmin is None and max_edge > 0:
            warn(
                f"TIN max triangle edge length ({max_edge} ft) was too short for the "
                f"survey transect spacing, resulting in an empty raster with no valid cells. "
                f"Automatically recovering by rebuilding TIN with edge delineation disabled..."
            )
            rmin, rmax, rmean = build_and_rasterize(0)

        if rmin is None:
            raise arcpy.ExecuteError(
                "Unable to generate valid bathymetric cells from the input .XYZ survey. "
                "Check that the survey coordinates match the CSAT template projection."
            )

        msg(f"Raw gridded Z range: {rmin:.2f} to {rmax:.2f} ft (Mean: {rmean:.2f} ft)")

        surf = Raster(raw_tin_tif)
        if "Positive" in sign_mode or ("Auto" in sign_mode and rmean > 0):
            msg("Converting positive soundings to CSAT negative elevations (Z * -1)...")
            surf = surf * -1.0

        if fill_gaps and last_z_ras:
            msg("Patching unsurveyed gaps with CSAT Last Survey raster...")
            base_z = clean_csat_nodata(Raster(last_z_ras))
            with arcpy.EnvManager(snapRaster=template_ras, cellSize=cell_size,
                                  outputCoordinateSystem=sr):
                surf = Con(IsNull(surf), base_z, surf)

        out_tif = save_raster_safe(surf, out_tif)
        fmin, fmax, fmean = get_raster_stats(out_tif)
        msg("")
        msg(f"Saved CSAT-aligned surface: {out_tif}")
        msg(f"Final Elevation Range     : {fmin:.2f} to {fmax:.2f} ft (Mean: {fmean:.2f} ft)")

        for item in (merged_pts, temp_tin, raw_tin_tif):
            if arcpy.Exists(item):
                arcpy.management.Delete(item)


# ---------------------------------------------------------------------------
# TOOL 2: Project Future Bathymetry ("What-If" Date)
# ---------------------------------------------------------------------------

class ProjectCSATBathymetry(object):
    def __init__(self):
        self.label = "2 - Project Future Bathymetry (What-If Dredge Date)"
        self.description = (
            "Projects channel bathymetry forward to a target contract or "
            "decision date using CSAT's Equation 18 math: "
            "Projected_Z = min(Current_Z + Rate_ftPerYr * (Days / 365), 0). "
            "Accepts either a CSAT Last Survey .tif or a new .XYZ surface "
            "created by Tool 1.")
        self.canRunInBackground = False

    def getParameterInfo(self):
        cur_ras = make_param(
            displayName="Current Bathymetry Raster (CSAT 'Last Surveys\\[Reach].tif' or Tool 1 Output)",
            name="cur_ras", datatype="DERasterDataset",
            parameterType="Required", direction="Input",
            help_text=(
                "Select the starting bathymetry raster representing current conditions. "
                "This can be CSAT's standard 'Last Surveys\\[Reach].tif' output OR a "
                "freshly gridded .XYZ survey raster created by Tool 1."
            )
        )

        rate_ras = make_param(
            displayName="CSAT Shoaling Rate Raster ('Shoaling Rates\\[Reach].tif' in ft/yr)",
            name="rate_ras", datatype="DERasterDataset",
            parameterType="Required", direction="Input",
            help_text=(
                "Select CSAT's 'Shoaling Rates\\[Reach].tif' raster for this reach. "
                "CSAT stores shoaling rates in feet per year (ft/yr), where positive "
                "values indicate shoaling (sediment accumulation) and negative values "
                "indicate scour."
            )
        )

        mode = make_param(
            displayName="Specify Forecast Horizon By",
            name="mode", datatype="GPString",
            parameterType="Required", direction="Input",
            default="Number of Days (e.g. 180 days)",
            help_text=(
                "Choose whether to enter a simple count of days (e.g., 180 days) OR "
                "pick the Current Survey Date and Target Decision/Dredge Date from "
                "calendar widgets so the tool calculates the exact days automatically."
            )
        )
        mode.filter.type = "ValueList"
        mode.filter.list = [
            "Number of Days (e.g. 180 days)",
            "Calendar Dates (Survey Date to Target Dredge Date)",
        ]

        days = make_param(
            displayName="Days to Project Forward",
            name="days", datatype="GPLong",
            parameterType="Optional", direction="Input", default=180,
            help_text=(
                "Number of days between the current survey and the future target "
                "decision/dredge date (e.g., 180 days = ~6 months; 365 days = 1 year)."
            )
        )

        survey_date = make_param(
            displayName="Current Survey Date",
            name="survey_date", datatype="GPDate",
            parameterType="Optional", direction="Input",
            help_text=(
                "The date the current bathymetry survey was collected (used as the "
                "start date when calculating elapsed days to the Target Date)."
            )
        )

        target_date = make_param(
            displayName="Target Decision / Dredge Date",
            name="target_date", datatype="GPDate",
            parameterType="Optional", direction="Input",
            help_text=(
                "The future date you want to project channel conditions to (e.g., "
                "planned dredge contract start date or environmental work window)."
            )
        )

        cap_rate = make_param(
            displayName="Cap Extreme Pixel Shoaling Rates at 10.0 ft/yr (Matches CSAT Forecast Rule)",
            name="cap_rate", datatype="GPBoolean",
            parameterType="Optional", direction="Input", default=True,
            help_text=(
                "Recommended (Checked). In CSAT v2.6.4 source code, individual pixel "
                "shoaling rates are capped at 10.0 ft/yr during volume forecasting so "
                "localized sonar spikes or bedform edges do not create unrealistic "
                "pinnacles over multi-month projections."
            )
        )

        allow_scour = make_param(
            displayName="Allow Negative Shoaling (Scour) Pixels During Projection",
            name="allow_scour", datatype="GPBoolean",
            parameterType="Optional", direction="Input", default=True,
            help_text=(
                "When checked (matches CSAT default), pixels with negative shoaling "
                "rates (scour) are allowed to deepen over time. Uncheck this box if "
                "you want a conservative projection where scour rates are set to 0 "
                "(so pixels can only shoal or stay flat, never deepen)."
            )
        )

        out_proj = make_param(
            displayName="Output Projected Bathymetry Raster (.tif)",
            name="out_proj", datatype="DERasterDataset",
            parameterType="Required", direction="Output",
            help_text=(
                "Output GeoTIFF path for the projected future bathymetry surface "
                "(in feet MLLW, negative down). Pass this output into Tool 3 to "
                "compute Required and Overdepth dredge volumes by polygon."
            )
        )

        return [cur_ras, rate_ras, mode, days, survey_date,
                target_date, cap_rate, allow_scour, out_proj]

    def isLicensed(self):
        return True

    def updateParameters(self, parameters):
        use_days = "Days" in (parameters[2].valueAsText or "")
        parameters[3].enabled = use_days
        parameters[4].enabled = not use_days
        parameters[5].enabled = not use_days
        return

    def updateMessages(self, parameters):
        use_days = "Days" in (parameters[2].valueAsText or "")
        if use_days:
            if parameters[3].value is None or int(parameters[3].value) <= 0:
                parameters[3].setErrorMessage("Enter a positive number of days.")
        else:
            d1, d2 = parameters[4].value, parameters[5].value
            if not d1 or not d2:
                parameters[5].setErrorMessage("Both Survey Date and Target Date are required.")
            elif d2 <= d1:
                parameters[5].setErrorMessage("Target Date must be after Current Survey Date.")
        return

    def execute(self, parameters, messages):
        cur_path = parameters[0].valueAsText
        rate_path = parameters[1].valueAsText
        mode = parameters[2].valueAsText
        cap_rate = bool(parameters[6].value)
        allow_scour = bool(parameters[7].value)
        out_tif = parameters[8].valueAsText

        if "Days" in mode:
            days = int(parameters[3].value)
        else:
            d1 = parameters[4].value
            d2 = parameters[5].value
            days = int((d2 - d1).days)

        check_licenses(need_sa=True)
        arcpy.env.overwriteOutput = True

        banner("TOOL 2 - PROJECT FUTURE BATHYMETRY (CSAT EQ. 18)")
        years = days / 365.0
        msg(f"Current Surface : {os.path.basename(cur_path)}")
        msg(f"CSAT Rate Raster: {os.path.basename(rate_path)}")
        msg(f"Forecast Horizon: {days} days ({years:.2f} years)")

        with arcpy.EnvManager(snapRaster=cur_path, cellSize=cur_path,
                              outputCoordinateSystem=cur_path):
            z_cur = clean_csat_nodata(Raster(cur_path))
            r_fpy = clean_csat_nodata(Raster(rate_path))

            _, _, z_mean = get_raster_stats(cur_path)
            if z_mean is not None and z_mean > 0:
                warn("Current Surface has a positive mean depth; converting to CSAT negative elevation (Z * -1).")
                z_cur = z_cur * -1.0

            if cap_rate:
                msg("Applying CSAT 10.0 ft/yr upper shoaling threshold...")
                r_fpy = Con(r_fpy > 10.0, 10.0, r_fpy)

            if not allow_scour:
                msg("Zeroing out negative (scour) rate pixels...")
                r_fpy = Con(r_fpy < 0.0, 0.0, r_fpy)

            # CSAT Eq. 18: z(t + dt) = min(z(t) + R * dt, 0.0)
            z_proj = z_cur + (r_fpy * years)
            z_proj = Con(z_proj > 0.0, 0.0, z_proj)
            out_tif = save_raster_safe(z_proj, out_tif)

        pmin, pmax, pmean = get_raster_stats(out_tif)
        msg("")
        msg(f"Saved Projected Bathymetry: {out_tif}")
        msg(f"Projected Elevation Range : {pmin:.2f} to {pmax:.2f} ft (Mean: {pmean:.2f} ft)")


# ---------------------------------------------------------------------------
# TOOL 3: Custom Polygon Volume & Decision Summary
# ---------------------------------------------------------------------------

class CustomVolumeAndSummary(object):
    def __init__(self):
        self.label = "3 - Custom Polygon Volume & Decision Summary"
        self.description = (
            "Calculates Required Dredge Volume (CY), Total Volume with Paid "
            "Overdepth (CY), Shoaled Footprint Area (sq ft), and Elevation / "
            "Shoaling Rate statistics inside custom polygons (sub-reaches, "
            "berths, hotspots, or contract boxes). Outputs a formatted table "
            "to the ArcGIS message pane and saves a CSV decision summary.")
        self.canRunInBackground = False

    def getParameterInfo(self):
        bathy_ras = make_param(
            displayName="Input Bathymetry Raster (Current or Projected .tif)",
            name="bathy_ras", datatype="DERasterDataset",
            parameterType="Required", direction="Input",
            help_text=(
                "Select the bathymetry raster to evaluate. This can be a projected "
                "bathymetry raster from Tool 2, a current .XYZ surface from Tool 1, "
                "or CSAT's 'Last Surveys\\[Reach].tif'."
            )
        )

        zones = make_param(
            displayName="Custom Polygons / Sub-Reaches / Dredge Boxes",
            name="zones", datatype="DEFeatureClass",
            parameterType="Required", direction="Input",
            help_text=(
                "Select a polygon feature class or shapefile defining the areas you "
                "want summarized (e.g., NCF reaches, custom dredge contract boxes, "
                "berths, turning basins, or shoaling hotspots)."
            )
        )

        zone_field = make_param(
            displayName="Polygon Name / ID Field",
            name="zone_field", datatype="Field",
            parameterType="Required", direction="Input",
            help_text=(
                "Select the attribute field in your polygon layer that uniquely "
                "identifies each zone (e.g., 'Reach_ID', 'Reach_Name', or 'Box_Name')."
            )
        )
        zone_field.parameterDependencies = ["zones"]

        req_depth = make_param(
            displayName="Required / Authorized Maintain Depth (ft, e.g. 37 or -37)",
            name="req_depth", datatype="GPDouble",
            parameterType="Required", direction="Input", default=-37.0,
            help_text=(
                "Enter the Required/Authorized channel maintenance depth in feet "
                "(e.g., enter 37 or -37 for a -37.0 ft MLLW channel). The tool "
                "automatically normalizes this value to a negative elevation and "
                "computes all sediment volume shallower than this plane."
            )
        )

        overdepth = make_param(
            displayName="Paid Overdepth / Advance Maintenance Allowance (ft, e.g. 2.0)",
            name="overdepth", datatype="GPDouble",
            parameterType="Optional", direction="Input", default=2.0,
            help_text=(
                "Enter the additional vertical overdepth or advance maintenance "
                "allowance in feet (e.g., 2.0 ft). If Required Depth is -37 ft and "
                "Overdepth is 2 ft, the tool reports both Required Volume (above -37 ft) "
                "and Total Dredge Volume with Overdepth (above -39 ft)."
            )
        )

        rate_ras = make_param(
            displayName="CSAT Shoaling Rate Raster (Optional - Adds Mean/Max Rate to Table)",
            name="rate_ras", datatype="DERasterDataset",
            parameterType="Optional", direction="Input",
            help_text=(
                "Optional: Select CSAT's 'Shoaling Rates\\[Reach].tif' raster to "
                "include the Mean and Maximum annual shoaling rate (ft/yr) inside "
                "each polygon in your decision summary table."
            )
        )

        out_csv = make_param(
            displayName="Output Decision Summary Table (.csv)",
            name="out_csv", datatype="DEFile",
            parameterType="Required", direction="Output",
            help_text=(
                "Output file path for the comma-separated (.csv) decision summary "
                "report, which can be opened directly in Microsoft Excel."
            )
        )
        out_csv.filter.list = ["csv", "CSV"]

        return [bathy_ras, zones, zone_field, req_depth,
                overdepth, rate_ras, out_csv]

    def isLicensed(self):
        return True

    def updateParameters(self, parameters):
        return

    def updateMessages(self, parameters):
        if parameters[4].value is not None and float(parameters[4].value) < 0:
            parameters[4].setErrorMessage("Overdepth allowance must be 0 or positive (e.g. 2.0).")
        return

    def execute(self, parameters, messages):
        bathy_path = parameters[0].valueAsText
        zones_path = parameters[1].valueAsText
        zone_field = parameters[2].valueAsText
        raw_req = float(parameters[3].value)
        od_allowance = float(parameters[4].value or 0.0)
        rate_path = parameters[5].valueAsText
        out_csv = prepare_csv_output_path(parameters[6].valueAsText)

        check_licenses(need_sa=True)
        arcpy.env.overwriteOutput = True

        banner("TOOL 3 - CUSTOM POLYGON VOLUME & DECISION SUMMARY")

        # 1. Smart Input Detection: Detect if user selected a Shoaling Rates raster as Bathymetry
        if bathy_path and "shoaling rates" in bathy_path.lower():
            cand_bathy = bathy_path.replace("Shoaling Rates", "Last Surveys").replace("shoaling rates", "Last Surveys")
            if os.path.isfile(cand_bathy):
                warn(f"Selected Bathymetry '{os.path.basename(bathy_path)}' is in a 'Shoaling Rates' directory.")
                msg(f"  -> Auto-paired corresponding bathymetry raster from Last Surveys: '{os.path.basename(cand_bathy)}'")
                if not rate_path:
                    rate_path = bathy_path
                    msg(f"  -> Assigned '{os.path.basename(bathy_path)}' as Shoaling Rate raster.")
                bathy_path = cand_bathy

        # 2. Auto-detect Shoaling Rate raster if left blank
        if not rate_path and bathy_path:
            cand_rate = bathy_path.replace("Last Surveys", "Shoaling Rates").replace("last surveys", "Shoaling Rates")
            if os.path.isfile(cand_rate):
                rate_path = cand_rate
                msg(f"Auto-detected matching Shoaling Rate raster: '{os.path.basename(rate_path)}'")

        # 3. Validate Zone Feature Class
        z_count = int(arcpy.management.GetCount(zones_path)[0])
        if z_count == 0:
            raise arcpy.ExecuteError(f"Zone feature class '{zones_path}' contains zero features.")

        desc_b = arcpy.Describe(bathy_path)
        bathy_sr = desc_b.spatialReference
        bathy_ext = desc_b.extent

        desc_z = arcpy.Describe(zones_path)
        zone_sr = desc_z.spatialReference

        zones_for_zs = zones_path
        if zone_sr.name != bathy_sr.name or zone_sr.factoryCode != bathy_sr.factoryCode:
            msg(f"Projecting zones from {zone_sr.name} to {bathy_sr.name}...")
            zones_proj = r"memory\zones_proj"
            if arcpy.Exists(zones_proj):
                arcpy.management.Delete(zones_proj)
            arcpy.management.Project(zones_path, zones_proj, bathy_sr)
            zones_for_zs = zones_proj
            desc_z = arcpy.Describe(zones_for_zs)

        z_ext = desc_z.extent

        def ext_overlaps(e1, e2):
            return not (e1.XMax < e2.XMin or e1.XMin > e2.XMax or e1.YMax < e2.YMin or e1.YMin > e2.YMax)

        # 4. Check Spatial Overlap & Auto-Switch to Matching Reach if Misaligned
        if not ext_overlaps(z_ext, bathy_ext):
            warn(f"Zones in '{os.path.basename(zones_path)}' do NOT overlap selected raster '{os.path.basename(bathy_path)}'!")
            msg(f"  Zone Extent : X [{z_ext.XMin:.1f}, {z_ext.XMax:.1f}], Y [{z_ext.YMin:.1f}, {z_ext.YMax:.1f}]")
            msg(f"  Bathy Extent: X [{bathy_ext.XMin:.1f}, {bathy_ext.XMax:.1f}], Y [{bathy_ext.YMin:.1f}, {bathy_ext.YMax:.1f}]")
            msg("Scanning local reach rasters for spatial overlap...")

            search_dirs = [os.path.dirname(bathy_path)]
            p_parent = os.path.dirname(os.path.dirname(bathy_path))
            ls_dir = os.path.join(p_parent, "Last Surveys")
            if os.path.isdir(ls_dir) and ls_dir not in search_dirs:
                search_dirs.append(ls_dir)

            overlap_cands = []
            for sdir in search_dirs:
                for f in glob.glob(os.path.join(sdir, "*.tif")):
                    try:
                        cdesc = arcpy.Describe(f)
                        if ext_overlaps(z_ext, cdesc.extent):
                            overlap_cands.append(f)
                    except Exception:
                        pass

            if overlap_cands:
                match_b = overlap_cands[0]
                msg(f"NOTICE: Found overlapping reach raster: '{os.path.basename(match_b)}'")
                msg(f"  -> Automatically switching bathymetry input to '{os.path.basename(match_b)}'.")
                bathy_path = match_b
                desc_b = arcpy.Describe(bathy_path)
                bathy_sr = desc_b.spatialReference
                bathy_ext = desc_b.extent
                if rate_path:
                    cand_rate_switched = os.path.join(os.path.dirname(rate_path), os.path.basename(match_b))
                    if os.path.isfile(cand_rate_switched):
                        rate_path = cand_rate_switched
                        msg(f"  -> Also switched Shoaling Rate raster to '{os.path.basename(rate_path)}'.")
            else:
                raise arcpy.ExecuteError(
                    f"Zone features in '{zones_path}' do not spatially overlap the selected bathymetry raster "
                    f"'{os.path.basename(bathy_path)}', and no overlapping reach rasters were found in '{os.path.dirname(bathy_path)}'. "
                    f"Please verify your polygon coordinates and reach selection."
                )

        req_elev = -abs(raw_req)
        od_elev = req_elev - abs(od_allowance)

        cell_w = float(desc_b.meanCellWidth)
        cell_h = float(desc_b.meanCellHeight)
        cell_area = cell_w * cell_h
        cy_factor = cell_area / 27.0

        msg(f"Bathymetry Surface : {os.path.basename(bathy_path)} (Cell Area: {cell_area:.1f} sq ft)")
        msg(f"Required Cut Elev  : {req_elev:.2f} ft MLLW")
        msg(f"Overdepth Cut Elev : {od_elev:.2f} ft MLLW (Allowance: {od_allowance:.2f} ft)")
        if rate_path:
            msg(f"Shoaling Rate Grid : {os.path.basename(rate_path)}")

        t_bathy = r"memory\zs_bathy"
        t_req = r"memory\zs_req"
        t_od = r"memory\zs_od"
        t_flag = r"memory\zs_flag"
        t_rate = r"memory\zs_rate"

        for t in (t_bathy, t_req, t_od, t_flag, t_rate):
            if arcpy.Exists(t):
                arcpy.management.Delete(t)

        with arcpy.EnvManager(snapRaster=bathy_path, cellSize=cell_w,
                              outputCoordinateSystem=bathy_sr, extent=None):
            z_ras = clean_csat_nodata(Raster(bathy_path))
            _, _, z_mean = get_raster_stats(bathy_path)
            if z_mean is not None and z_mean > 0:
                warn("Input bathymetry has positive mean depth; converting to negative elevation (Z * -1).")
                z_ras = z_ras * -1.0

            dz_req = Con(z_ras > req_elev, z_ras - req_elev, 0.0)
            dz_od = Con(z_ras > od_elev, z_ras - od_elev, 0.0)
            shoal_flag = Con(z_ras > req_elev, 1, 0)

            ZonalStatisticsAsTable(zones_for_zs, zone_field, z_ras, t_bathy, "DATA", "ALL")
            ZonalStatisticsAsTable(zones_for_zs, zone_field, dz_req, t_req, "DATA", "SUM")
            ZonalStatisticsAsTable(zones_for_zs, zone_field, dz_od, t_od, "DATA", "SUM")
            ZonalStatisticsAsTable(zones_for_zs, zone_field, shoal_flag, t_flag, "DATA", "SUM")

            rate_dict = {}
            if rate_path:
                r_ras = clean_csat_nodata(Raster(rate_path))
                ZonalStatisticsAsTable(zones_for_zs, zone_field, r_ras, t_rate, "DATA", "ALL")
                with arcpy.da.SearchCursor(t_rate, [zone_field, "MEAN", "MAX"]) as cur:
                    for zname, rmean, rmax in cur:
                        rate_dict[str(zname)] = (float(rmean or 0.0), float(rmax or 0.0))

        def read_sum_table(tbl):
            out = {}
            with arcpy.da.SearchCursor(tbl, [zone_field, "SUM"]) as cur:
                for zname, val in cur:
                    out[str(zname)] = float(val or 0.0)
            return out

        req_sums = read_sum_table(t_req)
        od_sums = read_sum_table(t_od)
        flag_sums = read_sum_table(t_flag)

        rows_out = []
        with arcpy.da.SearchCursor(
                t_bathy, [zone_field, "COUNT", "MIN", "MAX", "MEAN"]) as cur:
            for zname, cnt, zmin, zmax, zmean in cur:
                key = str(zname)
                vol_req_cy = round(req_sums.get(key, 0.0) * cy_factor, 0)
                vol_od_cy = round(od_sums.get(key, 0.0) * cy_factor, 0)
                shoal_sqft = round(flag_sums.get(key, 0.0) * cell_area, 0)
                tot_sqft = round(float(cnt or 0) * cell_area, 0)
                rmean, rmax = rate_dict.get(key, (None, None))

                rows_out.append({
                    "Polygon": key,
                    "Req_Elev_ft": req_elev,
                    "OD_Elev_ft": od_elev,
                    "Req_Vol_CY": int(vol_req_cy),
                    "Total_OD_Vol_CY": int(vol_od_cy),
                    "Shoaled_Area_sqft": int(shoal_sqft),
                    "Total_Area_sqft": int(tot_sqft),
                    "Min_Elev_ft": round(float(zmin), 2),
                    "Mean_Elev_ft": round(float(zmean), 2),
                    "Shallowest_Elev_ft": round(float(zmax), 2),
                    "Mean_Rate_ftPerYr": round(rmean, 2) if rmean is not None else "N/A",
                    "Max_Rate_ftPerYr": round(rmax, 2) if rmax is not None else "N/A",
                })

        msg("")
        hdr = f"{'Polygon':<20} | {'Req Vol (CY)':>14} | {'Total w/OD (CY)':>15} | {'Shallowest (ft)':>15} | {'Mean Rate (ft/yr)':>17}"
        msg(hdr)
        msg("-" * len(hdr))
        for r in rows_out:
            msg(f"{r['Polygon'][:20]:<20} | {r['Req_Vol_CY']:>14,d} | {r['Total_OD_Vol_CY']:>15,d} | {r['Shallowest_Elev_ft']:>15.2f} | {str(r['Mean_Rate_ftPerYr']):>17}")

        if rows_out:
            with open(out_csv, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows_out[0].keys()))
                writer.writeheader()
                writer.writerows(rows_out)
            msg("")
            msg(f"Decision summary saved to: {out_csv}")

        for t in (t_bathy, t_req, t_od, t_flag, t_rate, r"memory\zones_proj"):
            if arcpy.Exists(t):
                arcpy.management.Delete(t)
