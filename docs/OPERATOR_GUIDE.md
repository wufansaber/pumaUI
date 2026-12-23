# Puma 9980 UI Simulator Operator Guide

This application simulates the Puma 9980 software workflow for training and UI evaluation. It does not communicate with inspection hardware.

## Start the application

Run `Puma9980UI.exe` from the release folder. User recipes, queue entries, and simulated lot results are stored in `%LOCALAPPDATA%\Puma9980UI\recipes.json`.

If the JSON store cannot be read, the application preserves it as `recipes.corrupt-<timestamp>-<id>.json` and starts with a clean store.

## Recipe and wafer setup

1. Open or create an inspection recipe.
2. Configure Wafer Properties, Alignment, and Wafermap.
3. Define and validate at least one inspection test.
4. Assign the test to wafer slots in Lot Plan.
5. Optionally enable and order Wafer Post Processing operations.
6. Save the inspection recipe.

Use `Set Up > Wafer` for Wafer Properties, Alignment, Wafermap, Registration Site, Design Registration, DBC Setup, and defect-data attachment. Wafermap follows the manual order: Die Values, Scribe Lines, Edit Map, Reticle Size, Adjust Die Corner, then Finish. The simulator enforces alignment, die-pattern, reticle, and design-registration prerequisites before dependent pages become available.

Home returns to the Main Menu, whose Set Up Inspection, Run Inspection, Review Results, and Utilities commands match the manual's primary workflows. Setup returns to the active recipe's Recipe Overview and restores the left setup panel. End at the bottom of that panel also returns to the Main Menu; use `File > Exit` to close the application.

The left setup panel opens the primary workflow in the central workspace. Use the top navigation strip to move between major Wafer and Test pages or to return with Back, Forward, Home, and Setup. The Wafer button expands an inline horizontal drawer for Wafer Properties, Alignment, Wafer Map, and Select Defect Data; selecting a destination closes the drawer. Short parameter choices, confirmations, Save, Recipe Generation, warnings, and enlarged previews remain dialogs.

Use the Wafer Handling toolbar button to map a carrier, choose one of 25 slots on up to three displayed load ports, load/unload a wafer, align it, and change orientation. Laser Power Sensitive and Dark Wafer controls are available from Wafer Properties and Wafer Handling.

## Saving an inspection recipe

Open **Set Up > Save Inspection** or press **Ctrl+I**. Choose the device and step, then select a row under **Inspections** or type the name in **Inspection**.

- To keep the previous version, enter a new name and click **Save**. The saved recipe becomes the active inspection.
- To update an existing recipe, click **Save** or press **Enter**. Check the device, step and name in **Overwrite Confirmation**. Click **Save** to replace that recipe or **Cancel** to leave it unchanged.

Names beginning with an underscore are reserved for defaults. The Save window omits these entries. If you start from a default, enter a new name. The prefix restriction applies to the inspection name, not the device or step.

| `ENABLE_EXTENDED_NAMES` in `config.xml` | Recipe name limit | Lot result name limit |
| --- | ---: | ---: |
| 0 or missing | 80 characters | 64 characters |
| 1 | 32 characters | 16 characters |

## Inspection tests

Open `Set Up > Tests`. Add, copy, delete, rename, and orient tests in the test matrix. Configure Inspection Optics, Collection Optics, Fourier Filter, Care Areas, Light Training, Segmentation, Sample Plan, Sensitivity, Defect Filters, iDO/NEF classifiers, and Single Die Inspection from each test row. A test must pass validation before it can be assigned to a Lot Plan.

### NP Design Care Areas

1. Load and align a patterned wafer. In **Set Up > Tests**, select a defined **Random** or **Mixed** test. Use separate tests for NP Design and NP Image Care Areas. Hiding or disabling a group does not remove it.
2. Open **Care Areas** and create an **Entire Die** group. In **Advanced**, set **PDA Care Area** to **Include** for at least one enabled inspection group with a region, such as Entire Die. This is the simulator's check for Pixel Design Align.
3. Choose **Import > NP Design Care Area > Open NPCA...**. Select the file, enter the inspection step if needed, check the desired groups and click **OK**. Hover over a group name to see its layout and layer sources.
4. Register the imported group using corresponding sites, then verify it. Click **Finish** to apply the changes.

The simulator reads UTF-8 JSON or XML in a `.rlf` file. Each design record maps layers to Care Area Groups (CAGs). For MCA data, `cag_mapping` is also accepted in place of `layer_mapping`. Within each step, layers that point to the same group contribute to one CAG. Rectangles use normalized die coordinates in the order X, Y, width, height. A mapping without geometry creates an empty group. The simulator does not extract polygons from GDS files or decode proprietary binary RLF files.

```json
{
  "design_files": [
    {
      "inspection_step": "Metal",
      "layout": "logic.gds",
      "layer_mapping": {
        "7": {"name": "Logic", "cag_code": 12, "areas": [[0.1, 0.2, 0.2, 0.3]]}
      }
    }
  ]
}
```

The equivalent XML uses a design record for each layout.

```xml
<RLF>
  <DesignFile step="Metal" layout="logic.gds">
    <Layer id="7" cag="Logic" code="12">
      <Area x="0.1" y="0.2" width="0.2" height="0.3"/>
    </Layer>
  </DesignFile>
</RLF>
```

### NP Image Templates

For an aligned patterned wafer with Premap and Light Training complete, open `Set Up > Tests > NP Image Templates`. Select defect data, mark targets, choose **Import Marked**, then **Grab Images** and **Search POI**. Use the splitters to resize the list, previews and controls. **Finish** applies the search to this test. **Cancel** discards the draft. A test can contain 30 target types.

Use **Select Defect Data** to select a lot or import KLARF. Its arrow also opens JSON or KLARF files directly and controls **Import Patch Images** and **Import SEM Images**. Changing sources asks for confirmation before clearing existing templates in the draft. Click **Mark HotSpots**, select defects in Review, mark them and click **End** to return. **Import Marked** skips targets already in the grid. Readable Test, Reference, Difference and SEM images are embedded in the template. A missing Difference image is computed from Test and Reference.

Use Ctrl or Shift to select multiple original rows for deletion or flipping. Each flip has its own row, template ID (X, Y or XY suffix) and **Search** checkbox. Edit the original to update its flips. Toggle a flip on the original to remove it. Flips share the target's Care Area Group and do not consume extra target slots.

Click the wafer icon **Reference Die** to select a die on the map within the template page. **Cancel** keeps the previous selection. Confirming a different die clears the earlier capture and POI results. **Grab Images** collects missing images. Use the arrow and **Re-Grab all Images** to refresh every template. **Search POI** processes rows checked in the Search column. The blue **Information** button opens or closes the status panel above the controls.

Edit **Search Threshold** from 0.5 to 1 and check **Search** for each target to include. After **Search POI**, **Location** shows the first matched pixel and the number of additional matches. Hover over the cell to see all locations. **Linked Care Area** shows the associated group. A hatched cell means no current link.

After searching, click **Review** to inspect the POI lot with **NPI Template** and **NPI Confidence**. **Mark HotSpots** still opens the source lot. Finish the template and Tests pages to attach the results to the recipe. Clear **Create Care Areas from POI** to save the locations without generating groups. Generated groups carry an NP icon and a rectangle count in Care Areas. Registration, verification and offsets are unavailable. Changes to optics, cell pitch or pixel size require a new capture and search. Rotating the test removes its NP Image groups.

**TBI recipes.** Load and align the wafer, define the Premap die geometry and a patterned test, and complete Light Level Training. After **Grab Images**, **Finish** can save the POI search recipe alone. Run **Search POI** and click **Finish** to save both the search and run recipes in the current test. **Information** shows whether another search is needed. **Cancel** discards the edits.

The search recipe stores the checked POI patterns, variants and thresholds. The run recipe adds the matched POI and MCA centers, local measurements, group mapping and NanoPoint detection settings. Each target has a stable ID within its test. Flips share the target's CAG ID. The editable CAG Code is independent. Positions use integer pixels from the upper left. POI and noise offsets are measured from the MCA center on the original template, positive right and down.

The MCA defaults to 5 × 5 pixels and supports side lengths of 5–21 pixels. The noise box defaults to 64 × 64 and supports 48–80 pixels. The configured sizes apply at search time around the marked centers. After changing geometry or search thresholds, repeat **Search POI**. To retune detection without searching again, use **Sensitivity Setup > All Regions > Algorithm Parameters > Advanced Settings > NanoPoint Noise Multiplier**. The simulator compares the peak MCA signal with the local RMS noise times this multiplier.

**Inspection and setup scans.** Load a recipe with completed POI search. In **Run One Wafer**, select the tests and run normally to use saved thresholds. For a weak-signal setup scan, select **Collect Sensitivity Data > Sensitivity Tuner Data** and check **NP Setup Scan (Hot Scan)**. This simulator temporarily uses 0.1 × local noise for NP regions and keeps the recipe's MDAT settings. Leave the hot scan box clear to collect tuning data at normal sensitivity.

**Counts.** Open **NP Counts** during a run to see the cumulative simulated detections by test and template. **Snapshot Review** uses the same scan progress. In Review, select **Summary > NP Templates** for counts at detection, after processing and under the current Review filters. Select **Chart > NPI Template** to compare visible counts. The grid can show Detection Source, NPI Template, NPI Template ID, NPI Confidence, NPI Local Noise and NPI Threshold. Flips are counted separately.

**Review > Sensitivity Tuner > NP.** Select the test and template region. The histogram shows signal divided by local noise for samples in the lot. Labels indicate lower bin limits. Zero-noise samples have a separate bin. Edit the trial multiplier to preview the number retained. A signal must exceed the multiplier times local noise. The preview only evaluates recorded defects.

**Calculate** selects the highest multiplier in 0.1 increments up to 100 that retains every marked example in that region. With no marks, it retains every recorded example. This is a simulator rule. Calculation is unavailable if there is no usable noise measurement or no supported multiplier can retain the examples. Check the retained counts and use **Reset Region** to discard a trial. **Finish > Save & Exit** applies edits to the corresponding recipe regions for subsequent runs. A region override takes precedence over the test multiplier and also applies to its flips. **Cancel** leaves the recipe and the original lot measurements unchanged.

Select a row to inspect its **Template Image**. Click a point in the image and use the zoom slider or buttons to enlarge that region. **Zoom to Fit** restores the centered view. Turn on **Magnifier** and move the pointer over either image. **Magnifier Grid** adds pixel boundaries. Use the arrow beside **Blink** to alternate between any pair of Test, Reference and Difference, or all three. Click **Blink** again to stop.

Use **Draw CA** to draw a rectangle. Choose Care Area, Noise or POI under **Edit Box**, then drag inside the box to move it or drag its edge to resize. **Reset Boxes** centers all three boxes at their configured sizes. Repeat **Search POI** after changing box geometry or the search threshold.

**False Colors** and **Auto Scale** affect only the Difference preview. Clear Auto Scale to adjust the lower and upper limits with the two sliders or number fields. **Browse SEM Image** attaches a local file to the current row. **Show SEM Image** enables the blue SEM bounding box control. **Hide SEM Image** returns to the previously selected optical image. Defect records may include optional `sem_path` and `golden_path` fields. The Golden panel uses the reference image if no separate golden image is supplied.

Click **Show SEM Image**, then **Draw CA** on the horizontal SEM toolbar to compare the optical image on the left with the SEM image on the right. Use SEM Zoom, Fit, rotation and **FOV...** to prepare the view. The simulator uses horizontal fields of view in microns (`sem_fov_um`, `optical_fov_um`, each defaults to 25). The initial box comes from `sem_bounding_box` or PNG text metadata `DefectBoundingBox` or `BoundingBox`, given as [left, top, width, height] in pixels or fractions. Without a box, the editor starts in the center.

Drag the yellow box or its edges, or drag outside it to draw a replacement. The simulator ranks candidate locations by local grayscale correlation. Check the green location using **Match Results**, **SEM Image Overlay** and opacity. If necessary, click **Align Manually** and pick the same feature on the SEM image first and the optical image second. **Use Selected Care Area** applies the projected center at the configured MCA size. **Cancel Alignment** discards the alignment draft.

For image-based evaluation, select a JSON file with image paths relative to that file. For example,

```json
{
  "die_image_paths": {"0,0": "origin.png", "-2,1": "second.png"},
  "defects": [
    {"id": 1, "name": "Bridge", "marked": true, "image_path": "patch.png", "reference_path": "golden.png"}
  ]
}
```

Use aligned, equal-size die images keyed by column and row relative to the origin. For a single die, use `"die_image_path": "origin.png"` in place of the map. Search locates the pattern on the reference die at integer offsets and records local measurements at the same positions on each supplied die. Keep source images available for preview and repeat searches. Without a die image, the simulator labels the generated view **Simulated die**.

To capture a Test patch from the selected die, supply `"die_pixel": [140, 140]` on a defect record. Coordinates are zero-based integer pixels from the top left. The simulator stores a 256 × 256 patch centered on that point, padding outside the die image with zeros. Add `die_x` and `die_y` to select a defect die from the image map. Grab Images then captures the same location on the reference die and aligns the imported Test patch to the new defect patch. Without pixel coordinates, the simulator uses the supplied defect patch or its built-in pattern. A single image supplies the same data for every selection.

The simulator compares the peak difference inside the MCA (default 5 × 5 pixels) with **Noise ×** times the local RMS difference outside the MCA (default window 64 × 64 pixels). The initial multiplier is 3.0. The uniqueness indicator is the reciprocal of the match count. Changes to optics require grabbing and searching again. Changing pixel size or orientation also resets the template boxes.

## Lot Plan and post processing

Open Lot Plan from the left setup panel. Assign tests to any of 25 wafer slots, define test and unload repeats, choose backups/transfers, and protect the plan. A protected repeating plan exposes only Repeat Count while running.

Open Wafer Post Processing to enable and order Venn, Clustering, DSA/DSA+, Repeater, CAG, Spatial Population, Population Arbitration, Precision/Diversity Sampling, Defect Limits, and Excursion Reduction. Save complete schemes or selected operations as templates.

## Run one wafer

1. Select `Set Up > Setup Run > Run One Wafer` or press `F9`.
2. Enter a Lot ID and optional Wafer ID.
3. Select tests and optional repeat, transfer, backup, and Instant Review settings.
4. Click `Run One Wafer`.
5. Use `Pause` / `Continue`, `Snapshot Review`, or `Cancel...` while the simulated run is active.

Completed and aborted run results are saved to the local data store. Instant Review opens the completed result automatically.

## Inspection queue

Open `Run > Inspection Queue` or press `Ctrl+Q`. Add a job, select an inspection, enter cassette/material information, choose slots, and enter a Lot ID. Jobs can be started, cancelled, removed, viewed, or purged. Run logs remain attached to completed queue entries.

## Review results

Open `Run > Review Wafer` or press `F10`, then select a lot result. The Review workspace contains a Wafer Map, Defect Properties Grid, Image Gallery, Chart, and Summary.

- Use Left/Right to navigate defects.
- Press `M` to mark the current defect.
- Press `Ctrl+F` to filter by test, class code, signal, size, mark, or review state.
- Configure analysis operations with `Analysis...`.
- Simulate image or lot transfer with `Send Images` and `Send Lot`.
- Press `Ctrl+E` to export the visible defect set as KLARF text.

Use the synchronized map, grid, gallery, chart, folders, summaries, Filter and Analysis pipeline, classification, image grabbing, transfer, and result export tools. Imported KLARF results can be matched to a recipe and adjusted by defect or die-origin offsets.

## DBB and sizing

After Alignment, Reticle Qualification, and Pixel Perfect are ready, use `Set Up > Wafer > Design Registration`, then DBC Setup and Design Based Binning. Open `Review > DBB View...` for the five-pane Wafer/Design map, visual Clip Gallery, DBC Classifier, Defect Grid, Folder/Chart view, and Analysis Toolbox. Real RDF/DBC servers are not contacted.

Use `Set Up > Sizing...` to configure scale factors and cut lines. Use `Review > Sizing Setup Tool...` for reference-size import, maps, scatter plots, histograms, defect sets, XML recipe exchange, and lot consolidation. SEM acquisition is simulated.

## XP Offline Setup

1. Add at least one Registration Site to a valid Base Recipe.
2. Open `Set Up > Recipe Generation...`.
3. Select Base and optional Source recipes, add layers, choose Production, Hot Scan, or OSTS mode, and generate AutoLearn-Ready recipes.
4. Use `Tools > Manual Assist for AutoDerivative...` to configure or simulate AutoLearn completion/failure.
5. Use `Tools > Recipe Distribution System...` for local version, production-approval, and distribution records.
6. Use `Utilities > Recipe Comparator...` to load, compare, edit, and save Local/RDS recipes.

Use `Utilities > GDS2CA Converter...` to create a local Care Area component from CAGDS metadata plus Mapping/Config CSV files, or select Use Default Data. `Tools > CAG Editor...` assigns fixed or sequential CAG Codes from 1 through 32000. Proprietary binary polygon decoding and physical registration remain external boundaries.

## System utilities

`Utilities` contains subsystem initialization, preventive maintenance, logs, options, Equipment Constants, inspection cleanup, ERC, Send Lots, and Rename Lot. `Tools` contains job/substrate/carrier management, data transfer, SECS simulation, security, preferences, Signal Tower, load-port indicators, E116, logging, backup/archive/restore, Disk Admin, and remote tool configuration. Cleanup, backup, host, and equipment commands only update local simulator state.

## Safety and scope

All wafer motion, optics, inspection, alarms, transfer, and recovery behavior is simulated. Do not connect this application to production equipment without a separately reviewed hardware adapter, equipment-state model, safety interlocks, and factory integration controls.
