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

### Swath coverage

In **Setup > Tests**, open **Coverage %** in the desired test column. The choices are **100** (default), **50**, **25** and **12**. The last choice means one swath in eight, or 12.5%. Coverage selects swaths within inspection areas and keeps the die selection unchanged.

Right-click the percentage to select **Die Based** (default) or **Reticle Based**. Hover over the field to see the current basis and cycle length. For six swaths at 50%, Die Based scans 1, 3 and 5 on the first inspected die row, then 2, 4 and 6 on the next. Reticle Based keeps the same selection throughout each reticle row before switching. With two die rows per reticle, the sequence is odd, odd, even, even.

Use Reticle Based when the plan has enough reticle rows for a full cycle. Allow two rows at 50%, four at 25% or eight at 12%. For simulated sites without instrument swath IDs, the simulator uses the vertical position within the die and defaults to eight equal bands per die.

### Inspection Sample Plan

1. In **Setup > Tests**, select a test and open **Sample Plan**. **Full Die** uses complete valid dies. **Partial Die** requires **Allow Partial Die** in Edit Map and defaults to a 2,000 µm exclusion boundary. **Inner Die** requires subdivisions defined in Wafer Map. Only complete subdivisions are scanned.
2. Choose **Primary Threshold** (violet) or **Secondary Threshold** (yellow) to use the corresponding algorithm settings. **Do Not Inspect** skips the die. **Do Not Report** scans it for reference but omits its results and area from reporting.
3. The four **Apply Mode to Annular** icons preview the selected mode color. To change the map, click a die, drag across a rectangle or click an annular button. **Entire Wafer** applies the mode to all eligible dies, including those previously skipped. Choose **Primary Threshold > Entire Wafer** to restore primary inspection across the wafer. **Edge Dies** selects each full row's two ends or the dies intersecting the Partial or Inner boundary. **Inside Dies** selects dies entirely within the distance boundary. **Outside Dies** selects the remaining eligible dies. The distance and percentage fields stay synchronized.
4. To inspect alternate rows, choose **Primary Threshold**. Under **Apply Mode to Die Rows**, set **Starting at row** to **1**, choose **50% of rows** or enter **1 out of 2**, then click **Apply**. Check the highlighted rows and the inspectable die count below the map.
5. The **VI** section appears after **Load Master Plan** on the current test. **VI Sample Plan** and **Apply Test Sample Plan to VI** are read-only labels. Click **Finish** to retain this test's plan or **Cancel** to discard changes. Save the inspection to persist the recipe.

#### Apply mode to die rows

Row numbers start at 1 on the wafer map. Starting at row 3 with **2 out of 5** selects rows 3, 4, 8, 9 and so on. The percentage presets set the two row counts. You can edit them to group consecutive rows, for example **2 out of 4**. Changes take effect when you click **Apply**. The percentage of dies inspected can differ from the row percentage because the rows vary in length.

**Primary Threshold** and **Secondary Threshold** inspect only the matching rows. The plan skips rows before the starting row and all gaps in the pattern. **Do Not Inspect** and **Do Not Report** change only the matching rows and preserve the other assignments. In Random mode each scanned row needs at least two adjacent dies. Three are recommended. Unreported dies count toward this requirement.

#### Storage

Under **Apply Mode to Die Rows**, click **Apply Test Plan to Storage** to copy the current plan to this test’s storage settings. The separate **Storage Sample Plan** editor is disabled. Later edits to the inspection plan, loading a master, or pasting a different plan leave the stored copy unchanged. Apply again to update the copy. Click **Finish** to keep changes or **Cancel** to discard them.

#### More sample plan options

Open **MORE** in the upper-right corner of **Choose Sample Options**.

- **Die Inspection Pattern** shows or hides the pattern beneath **Apply Mode to Die Rows**. The top slider sets columns and the left slider sets rows. Dark cells are selected. Click a cell to toggle it, or use **Fill**, **Clear** or **Invert** for the entire tile. The arrows shift the tile by one die with wraparound. **Delete** restores the default tile. **MyPattern** recalls the last applied tile.
  Select **Apply Pattern** to repeat the tile over the current wafer map. Primary and Secondary skip unmarked die. Do Not Inspect and Do Not Report affect only marked die. **Undo** and **Redo** restore both the tile and the wafer selection.
- **Toggle Legend** opens a movable **Legend** window. It shows the current threshold colors, skipped die, origin die, edge exclusion boundary, reticle and the VI storage label. The crosshatch appears when **Do Not Report** is selected or used on the map. Drag the title bar to move the window. Select **Toggle Legend** again or use the close button to hide it.
- **Customize Colors** opens **Color Preferences - Display**.
- **Import KLARF Sample Plan** opens the file picker in **KlarfDir**.

#### Import a KLARF sample plan

1. Choose **MORE > Import KLARF Sample Plan**. The **Open** dialog initially shows **KLARF Files (*.001)**. Browse to a local folder or network share, select the file and click **Open**.
2. Check the wafer map and imported die count. The simulator reads the first **SampleTestPlan** record and matches die coordinates relative to the current map origin. It skips unavailable die. An invalid count, malformed coordinates, no matching die or a storage error leaves the plan unchanged.
3. Use **Undo** to return to the previous selection or **Finish** to keep the imported plan. The imported file remains in **KlarfDir**. Identical files with the same name are reused. Different files with the same name get a numbered suffix.

The simulator uses `%LOCALAPPDATA%\Puma9980UI\KlarfDir` by default. To use a tool share such as `\\KTInsptr1234\Usr\KlarfDir`, set `PUMA_KLARF_DIR` or the `klarf_dir` preference to the actual directory. The environment variable takes precedence.

#### Customize display colors

1. Choose **MORE > Customize Colors**. Select **Setup**, **Run**, **Review** or **Alignment** from **Category** on the right.
2. Double-click the item icon, choose a color and click **OK** in the color picker. **App Value** indicates a built-in value. A custom color shows its hexadecimal code. You can change categories without losing edits.
3. Click **Apply** to update the display and keep the window open. **OK** applies and closes. **Cancel** discards edits made since the last application. Display preferences apply across the application. Finish the sample plan to keep its Setup colors with the test.
4. **Save All** exports every category to a simulator `.cps` file. To reopen it, choose **Load .cps…** at the bottom of **Category**. **New Category…** copies the current category under a new name for editing and export.

**Restore Category** resets just the current category. **Restore Defaults** returns all categories to the built-in scheme. **Restore All** returns to the scheme present when the dialog opened. Use **Apply** or **OK** to confirm a restore.

To load a scheme at startup, set `COLOR_PREF_FILE_DISPLAY` in `config.xml` to the file path. A valid configured file takes precedence over saved display preferences. Saving a scheme leaves the XML unchanged.

#### Copy a sample plan between tests

1. In **Setup > Tests**, click the source test's column heading. The selected heading turns magenta.
2. Choose **Edit > Copy Sample Plan** or press **Ctrl+Shift+C**.
3. Click the target test's heading and choose **Edit > Paste Sample Plan** or press **Ctrl+Shift+V**. To reuse the same copy, select another target and paste again.

The target keeps its name, optics and existing VI data. Its coverage and die count update in the matrix. Pasting leaves the recipe master unchanged. Select **End** and save the inspection to keep the changes.

#### Master Sample Plan

Each recipe has one master. Open the source test's **Sample Plan**, click **Store as Master Plan**, then **Finish**. Storing again replaces the master. Existing test plans stay independent.

Open another test in the same recipe and click **Load Master Plan**. Review the wafer map and click **Finish** to keep the copy or **Cancel** to discard the changes. **Load Master Plan** is disabled until a master exists. The target test keeps its existing VI data. Save the inspection to retain the master across sessions.

#### Inspection Grid

For reticle-to-reticle inspection, typically select all die first. Under **Master Sample Plan** at the lower right, set **Grid Pitch** to the number of die columns in each reticle. The default of **1** uses die-to-die spacing and disables both shift buttons.

At a pitch of **3**, for example, dashed lines mark every third die column. Click **Left** or **Right** to move the boundaries one column at a time. Three shifts in the same direction return to the original position. Grid changes preserve die selections and thresholds. Use **Undo** or **Redo** to review changes, then click **Finish** to keep the grid with the plan.

#### Secondary threshold at the wafer edge

In **Full Die**, select **Secondary Threshold**, then click **Edge Dies**. The first and last valid die of each row turn yellow with the default colors. A row with one valid die is counted once. Gaps within a row do not create more edges. Existing interior assignments stay unchanged. Selecting **Primary Threshold** again changes the button previews only. Click **Edge Dies** again to apply Primary to the edges, or **Undo** to restore the previous assignments.

#### Inside and outside dies

Set **Distance from edge** in microns or as a percentage of the wafer radius. On a 300 mm wafer, 3% equals 4,500 µm. The dotted circle moves to the specified distance from the rim. Adjusting this reference leaves the current assignments and inspection area unchanged.

Choose **Secondary Threshold** and then **Outside Dies** to mark the outer band yellow. Choose **Primary Threshold** and then **Inside Dies** for the center. A die fully within the circle counts as inside, including a die just touching the line from within. A die extending across the line counts as outside.

With the same mode selected, switch between **Entire Wafer**, **Edge Dies**, **Outside Dies**, **Inside Dies** and **Apply Mode to Die Rows** to replace the current selection. A blue outline shows the new selection even when the threshold color stays the same. Switching back to an annular option restores earlier settings outside its selection. Changing mode or editing individual dies keeps the current assignments and starts a separate edit. Use **Undo** and **Redo** to step through the changes.

Set the wafer exclusion boundary in **Wafer Map > Edit Map**. For Partial or Inner Die, adjust **Die edge exclusion boundary** at the top of Sample Plan. Set **Coverage %** in the Tests grid.

### Algorithm parameters and sensitivity

Click **Setup > Tests > Sensitivity Setup > Sensitivity** to open **Sensitivity Parameters**. The main window stays on the current page with your edits intact. Move or minimize the dialog to continue working in the main window. Clicking **Sensitivity** again for the same test brings its dialog back to the front.

Each dialog edits the test named in its title, even if you select another test in the main window. Click **OK** to apply the changes to that test. **Cancel**, **Esc**, or closing the dialog discards the draft, including changes saved in child dialogs. Files saved separately are unaffected.

1. Select **1 (Left)**, **2 (Right)** or **3 (Center)**. Choose an algorithm in **Algo**. In **Region Data**, change the numeric values and check **Run Algo** for each region to inspect. **Run Algorithm** sets all regions on the current channel. A partial check indicates different settings across regions.
2. Select a region in the grid and click **Edit Parameters**. In **Algo Parameters**, switch regions using the top buttons. Set **Seg0** and **Seg1** values for each channel, toggle **RunAlgo**, and adjust **GAP** per channel. Expand or collapse a group by clicking its heading. The **SDI / Filters** tab provides the other algorithms and filter settings.
3. Select **CF2** or click **...** next to it. In **ChannelFusion2**, check the combinations to run, edit the thresholds for CF2_12, CF2_13, CF2_23 and CF2_123, and set each channel's Seg0 noise. **Save** applies these settings to the selected region. **Channel Fusion** on the main screen shows thresholds by region.
4. Click **Save** in Algo Parameters and **OK** in Sensitivity Parameters to apply the test changes. **Cancel** discards changes in the current dialog. Use **Load Parameters**, **Save Parameters** or **Delete Parameters** for a separate `.sens` file containing the sensitivity and filter settings.

Advanced setup requires PUMA Applications training. Fully re-optimize detection after changing preprocessing. **Histogram Remap** starts enabled for the whole wafer. **Projection Remap** is available for Logic regions in the main dialog and under **Advanced Algorithm Parameters**. Each channel starts with L₀ of 1450, K of 1 and Preconvolver set to None. Variable Noise Control starts disabled.

**HLAT** starts enabled. In **Region Data**, double-click a value in the row for the desired region. Each channel has its own **Threshold**, **Noise**, **Absmin**, **Gradient** and **Color**. New HLAT and Secondary HLAT settings start at 6.0, 1.0, 80, 0.2 and 0.2 respectively. Existing recipes retain their saved values. Enter finite, nonnegative numbers or use the spinner arrows. For segmented detections, use **Edit Parameters** to adjust the separate **Seg0** and **Seg1** values.

**FAST** has one editable parameter per region on the selected channel. Select **FAST** in **Algo** and double-click **Threshold** to enter a value. New FAST and Secondary FAST thresholds start at 6.0. **PostFilter** is disabled while viewing FAST and retains its saved setting. Check **Run Algo** for individual regions or **Run Algorithm** for every region on the current channel. Repeat for the other channels you want to inspect, then click **OK**.

**AutoSens** is intended for quiet layers. It has no user-adjustable threshold and can give poor results on noisy layers or layers with nuisance defects. Choose **AutoSens** in **Algo**, check **Run Algorithm** for the current channel, then use **Run Algo** in **Region Data** to select the regions to inspect. Repeat for the other channels. Click **OK** to apply the settings or **Cancel** to discard the draft.

Choose **Production** (the default) for conservative detection or **Engineering** for more aggressive detection. The mode applies across the test. To illustrate the difference, the simulator uses its existing Dim category. Production omits dark candidates with a simulated signal below 80 from AutoSens results. Engineering includes them. Other enabled detectors can still report those candidates. This rule applies only to the simulator.

**ArrayMode** assumes a stable noise floor. Use it in quiet regions with no visible pattern structure, such as Fourier-filtered arrays or bare areas. Select a channel and choose **ArrayMode** in **Algo**. In **Region Data**, double-click **Threshold**, **Noise** or **Absmin** to edit that region. New settings start at 6.0, 0.5 and 40 respectively. Check **Run Algo** only for suitable regions. ArrayMode can run alongside other detectors. **Dark Defect Factor** is unavailable while viewing ArrayMode. With **Enhanced Secondary Die** enabled, choose **Secondary ArrayMode** to edit independent values for secondary die.

**Wafer Scale Profile (WSP)** detects broad intensity changes that can span several die. Select a channel, choose **Wafer Scale Profile** in **Algo** and check **Run Algorithm**. In **Region Data**, adjust **Mean Threshold** and **Max Threshold** for each region and clear **Run Algo** for regions to skip. Both thresholds start at 4095. Click **OK** to save. WSP can run alongside HLAT, FAST or AutoSens and can also be combined with ArrayMode, channel fusion and GAP Max Threshold.

WSP reports a candidate only when the raw regional mean exceeds **Mean Threshold** and the raw pixel intensity exceeds **Max Threshold**. Equality at either limit gives no WSP detection. The simulator scales channel samples from the wafer photo or simulated image to 0–4095. Lower both defaults to allow detections. The mean covers the region's care areas on the current die, or the wafer for wafer-based care areas. With no region mask the simulator uses the full image. Imported candidates need both `raw_mean_intensity` and `raw_intensity` when no image is available.

**Secondary die** are assigned by selecting **Secondary Threshold** in the test's Sample Plan. With **Enhanced Secondary Die** off, the simulator multiplies the primary channel or segment threshold by **Secondary Die Factor**. For example, a primary threshold of 6.0 and a factor of 1.5 give a secondary threshold of 9.0. The noise settings stay unchanged.

1. Tune **HLAT** for the primary die. Check **Enhanced Secondary Die**. The factor box shows 0 and is disabled while independent settings are in use.
2. Select **Secondary HLAT** in **Algo**. Set the five values for each region in **Region Data**. Check **Run Algo** for specific regions or **Run Algorithm** for all regions on the current channel. Repeat for each channel to inspect.
3. Click **OK** to apply the draft or **Cancel** to discard it. Turning off **Enhanced Secondary Die** restores the previous factor and clears the secondary run selections. The independent numeric values remain available the next time you enable the option.

Enabling HLAT, FAST or AutoSens in the region overview clears the other two across the test. Check every region after switching. Other algorithms can run alongside it by region. CF2 combines channel signals and CF3 combines signal-to-noise ratios. Select at least one fusion flavor before enabling channel fusion.

The simulator records the WIN collection selection and enabled CF2 combinations. It does not collect hardware WIN images or compute fused pixel signals. The e-Fence tabs are unavailable.

**Decoupled Channel Fusion** lets you tune HLAT fusion separately from the individual detectors.

1. In **Sensitivity Parameters**, open **Channel Fusion** and select **HLAT**. Enable **Enhanced Secondary Die** to configure **Secondary HLAT** independently.
2. Set **Threshold** and **Noise** in **Region Data**. Use **Run Algo** for each region or **Run Algorithm** for all regions. These switches control fusion independently of the three detector tabs.
3. Check **Decouple Channel Fusion** and click **Advanced Parameters > Algorithm**. Expand **HLAT** or **Secondary HLAT**, select the **DecoupledCFHLATRecipe** for the channel, then choose **REGION_PARAM_INFO** for the region. Double-click a value to edit **MinDiff** (Absmin), **Gradient**, **Noise**, **Color** or **PostFilter**.
4. Use **HLAT_CF_Recipe > REGION_PARAM_INFO** for the separate fusion **MinDiff**. Its **RunAlgo**, **Threshold** and **Noise** also appear in the Channel Fusion grid. Click **OK** in both windows to apply. **Save XML** and **Load XML** exchange the simulator's HLAT and fusion tree values for matching region names. General settings are on the **General** tab.

After a simulated run with decoupling enabled, the default Review Defect Grid shows the fusion MinDiff under **HLATCFAbsmin**. The **HLATCF_CH1_** and **HLATCF_CH2_** columns show the configured Noise, Absmin, Gradient and Color for each defect's region and threshold mode. The simulator reports recipe settings here. It does not measure per-defect hardware noise or reproduce the optical fusion algorithm.

**GAP** groups two independent settings. Select a detector tab and choose **GAP** in **Algo**. In **Region Data**, double-click **Max Threshold** or **Local Noise** for a region. Each channel has its own values, shared across segments. **Run Algorithm** is disabled. To enable or disable either feature, select the region and click **Edit Parameters**. Check the corresponding rows under **GAP**, click **Save**, then **OK**. Editing values alone preserves the existing switches.

- **Max Threshold** starts at 1500. It retains large events when the absolute intensity difference reaches or exceeds the limit, even when local noise suppresses the primary detection. The simulator uses `signal` if `intensity_difference` is unavailable. Enable HLAT, FAST, ArrayMode or WSP in the same region.
- **Local Noise** starts at 0.01. The filter suppresses HLAT, FAST and CF2 detections above this limit. The simulator uses a supplied `local_noise` measurement when available. For simulated scans it estimates local variation from the standard deviation of the surrounding pixels in a 3 × 3 channel image patch, divided by 255. The candidate pixel is excluded. Without a measurement or image the filter leaves that candidate unchanged. This estimate is specific to the simulator.

### Single Die Inspection

1. Load and align a patterned wafer. Match the stage to the current test orientation and open **Set Up > Tests > Sensitivity Setup > Single Die Inspection**.
2. Check **SDI** for individual groups or an entire region. Click **Measure Cell Size**. The main button grabs only missing or changed boxes. Use its arrow and **Re-Grab Images** to update all checked groups.
3. Check the detected pattern and channel scores. Red means below 50, yellow means 50 to below 75 and green means 75 or higher. For multiple boxes, each channel score is the mean across the boxes. **Minimal Consistency** appears only for multiple boxes and ranges from 0 to 1. The simulator uses the smallest ratio of shortest to longest measured pitch across the repeating axes.
4. Review each channel in **Original**, **Processed Image** or **Graph with Peaks**. The simulator plots normalized cross-correlation against pixel lag. The processed view shows absolute differences between neighboring repeats. If detection picked the wrong direction, choose **Force Horizontal** or **Force Vertical** and measure again.
5. To reposition a crop, select its group and click **Edit Box**. Use **Move Stage** or **Shift+click** to center the cyan box on a repeating pattern. Click **Mark and Advance**. Use **Back** or **Next** to review other boxes. **Add Box** creates another crop for the same group. **Coordinates** allows precise resizing in fractions of die dimensions. Click **Done** and then **Measure Cell Size** to update the changed boxes.
6. Use **Advanced** for group parameters. Click **Finish** to apply the setup or **Cancel** to discard edits.

The PUMA-DEMO-300 simulator takes the three channel inputs from the RGB planes of a wafer photograph. Treat pitches and scores as simulated estimates.

### SDI algorithm parameters

1. Open **Sensitivity Setup > Sensitivity > Edit Parameters > SDI / Filters**. Use **Select Region** to choose a sensitivity region. **All Regions** applies edits to every region. A partially checked switch indicates that regions differ.
2. Under **Single Die Inspection**, check **Run SDI** for individual channels and **Run CF SDI** for channel fusion. These switches toggle all segments in their respective tables. Use the separate **Secondary Single Die Inspection** switches if needed.
3. Edit **Threshold** and select the segments to **Run** or **Enable**. Each enabled algorithm needs at least one active segment. **Segment Mask** selects the mask shared by both segments of the corresponding fusion pair or triplet.
4. Click **Save** and then **OK** to apply the changes or **Cancel** to discard them.

### Enable SDI in Test Summary

1. In **Setup > Tests**, find **Run Single Die Inspection** between **Optics Name** and **Focus Offset**. After you finish SDI measurement, the grid focuses this row in the current test column.
2. Check the box for each test that should run SDI. Measuring cell size and configuring **Run SDI** or **Run CF SDI** leave this test switch unchanged. Clearing it retains the measurements and algorithm settings.
3. If cell size is missing, complete **Measure Cell Size** in **Sensitivity Setup > Single Die Inspection**. Choose **End** to leave Sensitivity Setup, then **End** in Tests and **File > Save Inspection** to keep the settings.

### Move SDI images to another simulator

1. After **Measure Cell Size**, choose **Finish**, leave Tests and save the inspection. Each measured image box has its own folder containing **Ch1.png**, **Ch2.png** and **Ch3.png**. Re-grabbing creates a new folder on save. Existing recipe copies keep their original images.
2. In **Select Inspection**, select the recipe and click **Open selected recipe path**. Double-click each **SdiImages-1**, **SdiImages-2** and subsequent shortcut. Copy the entire target folder with its original name. The shortcuts alone do not contain images.
3. Place the folders directly under **%LOCALAPPDATA%\Puma9980UI\Images** on the destination simulator. For a custom recipe store, use **Images** next to **recipes.json**.
4. If the simulator recipe is absent on the destination, copy **recipe.json** from the source recipe folder. Choose **Recipe Generation > Import Recipe > Browse recipe.json...** and select the file. This importer reads simulator JSON. Native equipment XML and proprietary image formats require conversion.
5. Reopen the recipe and return to **Sensitivity Setup > Single Die Inspection** with the simulated patterned wafer loaded and aligned. A missing or unreadable channel makes the box unavailable. Hover over the preview to see the expected folder. Restore the complete folder and reopen the recipe.

Older simulator recipes with only measurement coordinates use the original simulator crop on first save. Once an image folder is referenced, the viewer uses its saved pixels for the original, processed and graph views.

### Define Don't Care Areas

1. In **Set Up > Tests > Care Areas**, click **DCA** in the Care Area Groups pane. The **Edit Care Area** controls appear under Die View. The red crosshair starts just inside the upper-left corner of the die.
2. Position the crosshair at the upper-left corner of the region to exclude. Use **Shift+click**, **Move Stage** or the joystick. Click **Start Care Area** to mark the first corner.
3. Move to the lower-right corner and click **Finish Care Area**. The active DCA group appears with white crosshatching over a dark background, including where it overlaps **Entire Die**.
4. Repeat the two marks to add another rectangle. To repeat the last rectangle, move to the lower-right limit of the desired array and click **Fill**. Use **Fill Settings** to adjust the array before clicking **Done**.
5. Click **Done** to end group editing, then **Finish** to apply the changes to the test. **Show** affects visibility only. Clear **Enabled** to stop excluding the group from inspection.

### Edit a Care Area or Don't Care Area group

1. Click a rectangle in **Die View** or its group name in **Care Area Groups**. Check the crosshatching, then click **Edit**. The red crosshair moves to the lower-right corner of the last saved rectangle.
2. Click **Undo** once to retain the upper-left corner and reselect the lower-right corner. Click **Undo** again to clear the upper-left mark. Continue back through earlier rectangles as needed. **Redo** restores one mark at a time.
3. Move the crosshair with **Shift+click**, **Move Stage** or the joystick. Click **Start Care Area** for a new upper-left corner or **Finish Care Area** for the lower-right corner. A new mark clears the remaining redo steps.
4. To add rectangles, repeat **Start Care Area** and **Finish Care Area**. To repeat the last rectangle, move to the lower-right limit and click **Fill**. Dragging from inside an existing rectangle redraws it.
5. Click **Done** to keep the group changes or **Cancel** to restore the original group. After **Done**, the toolbar **Undo** reverses the entire edit.

### Delete Care Area groups

1. Select a group in **Die View** or the **Care Area Groups** grid. Hold **Ctrl** and click additional rows to select multiple groups. Only the first group still selected shows crosshatching in Die View.
2. Click **Delete**. Check the confirmation for dependent groups. Deleting a parent also removes its Page Break subgroups and any derived groups that depend on it, including nested groups.
3. Click **Yes** to delete or **No** to keep the groups. Confirmed deletion clears the geometry Undo and Redo history.

To remove every group in the current test, right-click the grid, choose **Delete All Groups** and confirm with **Yes**.

### Copy and paste Care Area groups

1. Click a group in **Wafer View**, **Die View** or the **Care Area Groups** grid. To copy several groups, hold **Ctrl** and click additional rows. Select the group you want to position first.
2. Click **Copy**. The red crosshair marks the upper-left corner of the first rectangle in that first group. If the group is empty, the copies retain their original positions.
3. Move the crosshair to the target with **Move Stage**, the joystick or **Shift+click**. Click **Paste**. The copies keep their sizes, relative positions and grid priority order. The originals stay in place.
4. If any rectangle would go outside the die, the entire paste is rejected. Move the crosshair and click **Paste** again. **Undo** removes the whole pasted set in one step.

### Move Care Area groups

1. Select a group in **Wafer View**, **Die View** or the **Care Area Groups** grid. For multiple groups, hold **Ctrl** and click additional rows. The first selected group sets the anchor.
2. Click **Cut** (scissors). The red crosshair marks the upper-left corner of the first rectangle in the anchor group. The original groups stay in place until you paste.
3. Position the crosshair with the joystick, **Move Stage** or **Shift+click**. Click **Paste** to move the selection together. Group names, CAG codes, thresholds and grid order stay the same. Moving an ACA also moves its Page Breaks.
4. If the move would place a rectangle outside the die, reposition the crosshair and retry. Press **Esc** to cancel a pending move. After pasting, **Undo** reverses the whole move and **Redo** restores it.

Intersection groups follow their parents automatically. To move an intersection, move its parent groups.

### Apply a measured offset to Care Area groups

1. Select a group in Die View, Wafer View or the group grid. Ctrl+click additional grid rows to move multiple groups together. Click **Apply Offset** beside **More**, or choose **More > Apply Offset**.
2. The red crosshair starts at the upper-left corner of the first rectangle in the first group you clicked. To change the anchor, click **Undo** and choose a corner. Alternatively, move the crosshair and click **Mark Site** to set a custom anchor.
3. Enter **X Offset** and **Y Offset** in microns. Positive X moves right and positive Y moves down. You can also click the view or use the joystick or **Move Stage** arrows. The step starts at 2 µm. The dashed outlines show the proposed positions.
4. Click **Mark Site** to preview the moved groups. Click **Done** to commit the move, **Undo** to choose another anchor or **Cancel** to restore the original stage and groups. The main view's **Undo** reverses a committed move as one operation.

If any selected rectangle would move outside the die, correct the offset and mark again. An ACA moves with its training area and page breaks. NP Image and intersection groups cannot be offset directly.

### Adjust Care Area borders for one test

1. Open **Tests > Care Areas** for the test and choose **More > Select Setup Care Areas Border**. No group selection is needed.
2. In **Border Sizes**, set **X** for the left and right edges and **Y** for the top and bottom edges in microns. **Reset** restores both simulator defaults (2 µm per axis). The overlap hint updates with the values.
3. Allow at least twice the corresponding border where rectangles meet. For example, an X border of 3 µm needs at least 6 µm of horizontal overlap to avoid a gap. A narrow border can admit false edge defects. A wide border can exclude real defects.
4. **Always Use Default Order** starts checked. The list follows the sensitivity region order within each region type. Adding, renaming or deleting a threshold updates the list. To override it, clear the checkbox, select a threshold and click **Move Up** or **Move Down**. Place less sensitive thresholds first. **Default Order** restores the list once. Check **Always Use Default Order** to keep it automatic and lock the controls.
5. Click **OK** to apply the settings or **Cancel** to discard the dialog changes. Click **Finish** in Care Areas to keep the edits in the test. The inspection mask and CAG coverage report use the borders. The editor keeps the original rectangle edges visible.

Set **Region Type** under **Sensitivity > Edit > Care Area Threshold**. Logic (random, unfiltered) takes precedence over Array (Fourier-filtered) even with manual ordering. **Move Up** and **Move Down** allow changes only within a type. The simulator assigns shared border pixels to the earlier threshold where another region already provides coverage. Where the interiors overlap, the group grid determines priority. **Do Not Inspect** always expands outward by the X/Y border and cannot be reordered. Check legacy region types before running a mixed test.

### Import Care Area components into the current test

1. Open **Tests > Care Areas** for the target test. Click **Import** or **Import > Care Area**. In **Open Recipe Component - Care Area**, choose a device under **Local** and select the component. **Show Latest Production** limits the list to components whose latest saved version has Production approval. Use **Open Component** for a JSON or XML file. For a generated GDS2CA file, use **Import > Care Area GDS** and open the converter's JSON output.
2. Click **OK** to append all groups in the selected step. Use **Groups...** to select a subset. For a file with multiple steps, choose the **Inspection Step** first. The simulator compares the component width and height with the recipe die pitch in microns. Each axis may differ by up to 1.0 µm. This simulator setting is defined by `CARE_AREA_DIE_TOLERANCE_UM` in `puma_ui/machine_profile.py`.
3. If either difference exceeds the limit, the message shows both sizes. Select the matching file or step and retry. The current groups remain unchanged. Older files without dimensions can still be imported with a warning. Verify their geometry before registration.
4. Ordinary Care Areas use the target test's **R1**. If absent, the simulator creates R1 from the first target threshold. Don’t Care Areas remain excluded. Duplicate names receive a numeric suffix. Select an imported group to **Edit** or **Delete** it. **Undo** removes the imported groups together and leaves threshold definitions intact.
5. Register and verify the imported groups, then click **Finish**.

JSON components can specify `die_size_um` as a width and height pair at the file or step level. XML accepts `<DieSize width="5100" height="16600"/>`. Rectangle coordinates are fractions of the die. A GDS2CA config CSV can specify `DieWidthUm` and `DieHeightUm`.

### Register a Care Area group from another recipe

1. Select the imported group in **Care Area Groups** and click **Register**. The stage moves to the upper-left corner of its first rectangle on the current wafer map.
2. Check the corner. If needed, click the die to reposition the stage or use Ctrl+click to snap to a nearby corner. X and Y are fractions of the die dimensions. The stage readout is in microns relative to the wafer center.
3. Click **Mark**. The selected group and its embedded exclusions move together in the preview. Use **Undo** to mark a different site. **Cancel** discards the registration and restores the previous stage position.
4. Click **Done** to save registration alone, or click **Verify Group** to check each region immediately. **Done** in the verification window saves both steps. **Cancel** in verification returns to the marked registration for review. You can also verify later with **More > Verify Group**.

### Re-register a GDS2CA component

1. Select one registered GDS2CA group and choose **More > Re-Register**. The stage moves to the saved second site. For an unregistered group, use **Register** to mark two distinct sites first. A legacy one-site record opens at its saved first site and prompts for the missing second site.
2. Click **Undo** once to remove the second mark or twice to redefine both marks. Click the die or enter X and Y as fractions of its width and height. Ctrl+click snaps to a nearby corner. Click **Mark First Site** or **Mark Second Site** as prompted.
3. Click **Done** to apply the registration to the selected group, then verify it again. **Cancel** restores the previous stage position and keeps the original geometry, sites and verification status.

The simulator anchors the group at the first site and scales it uniformly by the change in physical distance between the two sites. A change that would move a rectangle outside the die must be corrected before saving.

### Verify the corners of an imported Care Area group

1. Select one registered imported group or a subgroup and choose **More > Verify Group**. The crosshair starts at the upper-left corner of the first region. The stage readout uses the current wafer center as its origin and displays microns.
2. Check the highlighted region and click **Mark**. A green check marks its lower-right corner. The crosshair moves to the upper-left corner of the next region. Repeat once per region.
3. After the last mark, click **Done** to verify only the selected group. The stage remains at the final lower-right corner. **Cancel** restores the previous stage position and leaves the verification status unchanged. If a corner is out of bounds, cancel and correct the group before retrying.

### Define an Auto Care Area and Page Breaks

1. In **Set Up > Tests > Care Areas**, click **ACA**. The group appears immediately. Use the **Edit Auto Care Area** controls below Die View. Click or Shift+click to move the red crosshair and use **Move Stage** for fine adjustments.
2. Click **Start Search Area** at the upper-left corner. The blue cross marks the start. Move to the lower-right corner and click **Finish Search Area**. To pause here, click **Done**. Select the group and click **Edit** to resume. Rename the group in the grid after leaving the editor.
3. Set **Use Test Optics** and **Skip Fourier Filter** as needed. Inside the hatched search region, use **Start ACA Training Area** and **Finish ACA Training Area** to mark a repeating block from upper left to lower right. Choose at least four cells with no page breaks. The editor checks that each dimension exceeds three times the corresponding Care Area Border.
4. Click **Generate Page Break**. Check the black bands and the horizontal and vertical **Count** values. The simulator repeats the training block geometrically. It stores optics, filter and CIB settings without processing live optical images.
5. Click **Done** to keep the changes or **Cancel** to restore the previous groups. Click **Finish** to return to Tests. Enabled Page Breaks under an enabled ACA are **Do Not Inspect** regions. Hiding a band changes only its visibility.

Use **Coordinates / DRAM Example** to adjust normalized coordinates or load a training example. Regenerating existing Page Breaks asks for confirmation before replacing any manual edits.

### Edit ACA Page Breaks

Select the parent **ACA** and click **Edit** to change the training block. The crosshair returns to the last corner. Click **Undo** once to change just that corner, or twice to mark both corners again. Click **Generate Page Break** and confirm replacement of the existing bands, including any manual edits. **Done** keeps the result.

Select a **Horizontal Page Break** or **Vertical Page Break** subgroup and click **Edit** to work on individual bands in Die View.

- **Move** — Click a hatched band, choose a group of the same orientation or **Create PageBreak Group**, then click **Move Rect**. The moved band loses its hatching. The source group remains selected.
- **Delete** — Click **Undo** to remove the most recent band first. **Redo** restores it. If a start mark is pending, Undo clears that mark first.
- **Draw** — Position the crosshair on one boundary and click **Start Page Break**. Move to the opposite boundary and click **Finish PageBreak**. Either order works. Vertical bands span the height of the search region and horizontal bands span its width.
- **Repeat** — Draw two bands manually, then click **Repeat Page Break** to continue at the same interval with the last band's width or height. A warning appears if the next band would extend outside the search region.

**Done** keeps the changes. **Cancel** restores all groups, including any bands moved during the edit.

### Sort or combine Page Break groups

1. Select the Page Break groups in **Care Area Groups** and open **More > Sort PageBreak Group**. Select rows in **Sorted Groups** to highlight their bands in magenta in Die View. Each row shows the count and size of matching bands from a source group.
2. For automatic sorting, set **Size Separation Between Page Breaks** in microns and click **Update**. The default is 0.500 µm. Vertical bands use width and horizontal bands use height. A new group starts when the size exceeds the smallest size in the current group by more than the separation.
3. To combine subgroups, hold **Ctrl** and click two or more rows. Right-click a selected row and choose **Combine Groups**. The preview immediately assigns the highest selected subgroup number to the selected rows. For example, selecting rows 1 and 2 assigns both to group 2. Only combine rows with the same ACA, orientation and Enabled state.
4. To choose a different destination, enter the same number in **Groups** for each row to combine and click **Update**. Use the original number of one of those rows, shown at the end of its subgroup name.
5. Check the preview. **OK** saves it, and **Cancel** discards it. Changing the separation recalculates the automatic assignments on the next **Update**. After saving, **Undo** in Die View restores the previous grouping.

### Create a Grow/Shrink group

1. Select a group in **Care Area Groups** and choose **Derived > Grow/Shrink**. The editor opens below Die View. Keep the suggested name or enter a unique one.
2. Enter a signed distance in microns for each edge. Positive values move the edge outward and negative values move it inward. The hatched preview shows the derived rectangles. When two layers share a threshold, Die View uses a contrasting color to distinguish them.
3. To measure an edge, click its **Measure** button. Place the crosshair on the original edge with **Shift+click**, **Move Stage** or the joystick and click **Mark First Site**. Move to the new edge and click **Mark Second Site**. Only movement perpendicular to that edge contributes to the distance. **Undo** clears the first mark. **Cancel Measure** returns to the edge values without applying a measurement.
4. Click **Done** to add the group or **Cancel** to discard the preview. Select the same parent to create another group or select a derived group to nest a new one. Changes to a parent update its descendants. Deleting the parent removes them.
5. Click **Finish** to return to Tests.

### Create an intersection group

1. In **Care Area Groups**, hold **Ctrl** and select exactly two overlapping normal Care Area groups or two intersecting Page Break groups. An existing intersection can be a parent when both selections come from the same type of source. Mixing source types, selecting three or more groups, or selecting rectangles that only touch leaves **Intersect** unavailable.
2. Choose **Derived > Intersect**. The new group is named `Parent1_Parent2_Intersect` in grid order. Repeated names receive a numeric suffix. Die View hatches the overlap above the source groups. Check **Count** in the selected row. Three horizontal bands crossing two vertical bands produce six Care Areas.
3. Click **Edit** to see the two immediate parents in **Edit Intersection Group**. This panel is read-only, so its **Done** button is disabled. Click **Cancel** or press **Esc** to close the panel and keep the intersection.
4. Click **Done** in the Care Areas footer to dismiss the creation message. Repeat for additional groups, then click **Finish** to return to Tests.

The new group starts at the top of the grid so its threshold applies first. For Page Breaks, only the inspected portions of these crossings are opened. Borders, other Page Breaks and explicit Don't Care Areas still apply. Clearing **Enabled** closes crossings that no other enabled intersection covers. **Show** only controls visibility.

Intersection groups require no registration or verification. Cut, Copy and Apply Offset are unavailable. Edit a source group to recalculate its intersections. Deleting either parent removes all its dependent groups, including nested intersections.

### NP Design Care Areas

1. Load and align a patterned wafer. In **Set Up > Tests**, select a defined **Random** or **Mixed** test. Use separate tests for NP Design and NP Image Care Areas. Hiding or disabling a group does not remove it.
2. Open **Care Areas** and create an **Entire Die** group. In **Advanced**, set **PDA Care Area** to **Include** for at least one enabled inspection group with a region, such as Entire Die. This is the simulator's check for Pixel Design Align.
3. Click the arrow on **Import** and select **NP Design Care Area**. Choose an existing row in **Available NPCA Files in Recipe** or click **Open NPCA...**. In **Design File Browser**, use **Browse...** to load one or more local exports. Check the device, version, layout preview and **Inspection Step**, then click **OK**. The bundled **DEMO-300** sample has Metal-1 and Via-1 steps.
4. Select an **Inspection Step** or click **Custom...** to name a new step and choose groups from this file. Use the **Selected** checkboxes or **Select/Deselect All**. Only the selected file and step contribute groups to this import.
5. Set **Registration Source** to **Manual** and click **Register NPCA**. The registration view opens in the Care Areas workspace. Follow the steps below. The **Registered** column updates on **Finish**. Use **Correct Registration...** to revise the sites. You can also select an available registered design reference. Its registration is copied at selection time.
6. Click **OK** to apply the selection to the Care Areas draft. Hover over a group name to see its layout and layer sources. Verify the imported groups, then click **Finish** in Care Areas and Tests and save the inspection recipe. Correcting a file's registration resets verification for its linked groups across tests.

**Remove** asks for confirmation and detaches the file from the recipe. Existing groups keep their geometry and registration. The source file stays on disk. **Cancel** discards draft changes in the current window.

#### Register NPCA

1. On the left, pick a feature in the RDF. **Move To** centers a group. **Go To** uses the selected nanometer or micron units. **Layers** controls the visible groups. Use the wheel to zoom, right-drag to pan and **Fit** to reset either map.
2. Click **Mark Site >>**. Select the corresponding low-magnification position on the wafer at right and mark it. Refine the position with **Move Stage** and mark the high-magnification position. Repeat for a second, well-separated feature. Use **Prev** and **Next** to revisit marked sites.
3. **Advanced...** uses the same options as Design Registration. Manual requires two sets of marks. SemiAutomatic A2D requires one set when both reticle pitches are positive and two otherwise. Design Offsets and Scales uses the specified values without marks. Changing the advanced settings clears the draft marks.
4. Click **Align** to fit the registration and display the overlay. **Lock** links the design and wafer crosshairs. Inspect the match, then click **Verify** with **Overlay** enabled. Unlocking or hiding the overlay clears verification.
5. **Finish** returns to file selection with your groups still checked. **Cancel** restores the previous stage position and leaves the prior registration unchanged. File registration and subsequent Care Area Group verification are separate steps.

The simulator uses the high-magnification point pairs for a two-site similarity transform. It previews the registered layout on the wafer using the exported rectangles. It does not acquire camera images or perform instrument-side pattern matching.

#### Correct NP Design Care Area registration

1. Select one registered NP Design group in the Care Areas grid. Choose **Register/Verify > Register**. For a linked file without registration, complete **Register NPCA** first.
2. In Die View, position the red crosshair on the selected group and click **Mark NPDCA Site**. **Ctrl+left click** snaps to the nearest corner. Use **Move Stage** for fine adjustments, drag to zoom and right-drag to pan.
3. Position the crosshair on the corresponding design feature and click **Mark Design Site**. Snapping now uses only design corners. The simulator uses rectangles from the reference file's inspection step when available. Otherwise it uses the original NPCA step. Check **RDF Name** for the displayed source. Without an exported layout, position the design site manually.
4. Inspect the hatched group against the cyan design and check the X and Y shift in microns. **Back** lets you mark either site again. **Cancel** restores the previous stage and view. A shift that would move any rectangle outside the die cannot be applied.
5. Click **Done** to accept the translation and mark the selected group as verified. Click **Finish** in Care Areas to return to Tests. This correction leaves the file registration and other groups linked to that file unchanged.

#### Area Defined in Each CAG report

1. Select a test in **Set Up > Tests** and open **Care Areas**. **Generate** appears for tests with NP Design groups, a linked RDF, or **Run DBB** using the recipe's RDF. Files used only by other tests do not activate this button.
2. Click **Generate** and wait for the RTCM completion message. Click the chart icon beside **Generate** or choose **More > Area Defined in Each CAG report**. The report window shows progress and the final group count. For ordinary tests use **More** directly.
3. Compare **Inspected** with **Defined** in square microns. **Coverage** divides the simulated inspected area by the defined area. A dash means the group has no measurable defined area. Review the status for disabled groups, exclusions, border loss or lower priority.

The simulator measures the union of each group's rectangles on one die. It applies the configured borders, shared edge precedence and exclusion regions, then assigns overlapping interiors to the first eligible group. **Show** changes only the display. Changing the mask, expansion order or group priority requires a new **Generate**. This preview uses the simulator's scan geometry and does not measure physical equipment coverage.

#### NPCA file format

The simulator reads UTF-8 JSON or XML exports with `.mcarlf`, `.rlf`, `.rdf`, `.json` or `.xml` extensions. Optional root fields `device`, `name` and `version` identify the file. Each design record maps layers to Care Area Groups (CAGs). For MCA data, `cag_mapping` is also accepted in place of `layer_mapping`. Within each step, layers that point to the same group contribute to one CAG. Rectangles use normalized die coordinates in the order X, Y, width, height. A mapping without geometry creates an empty group. The simulator does not extract polygons from GDS files or decode proprietary binary RLF/RDF files.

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

### Import NP Image Care Areas

1. Load and align a patterned wafer. Select a defined test under **Set Up > Tests**. Open **Care Areas** and define **Entire Die**. NP Image and NP Design groups cannot coexist in one test, including hidden or disabled groups.
2. In the Care Area Groups pane, choose **Import > NP Image Care Area**. The **NP Image Care Area Selection** window lists the current test's completed POI search results. To create only selected groups, clear **Create Care Areas from POI** in **NP Image Templates** before finishing the search setup.
3. Alternatively, click **Open NPCA...** to load a local simulator JSON or XML component. Select the source and **Inspection Step**. File imports add geometry only. Use the current test's search results to link a group to an image template and its run recipe.
4. Check the desired groups or click **Select/Deselect All**. Check **Count** and the layout preview. A group already linked to the target or using an existing name cannot be imported twice. Click **OK** to add the selected groups to the draft, then **Finish** to apply them to the test. **Cancel** in Care Areas discards the draft.

JSON components use `inspection_steps` with a list of groups per step. Each group has a `name` and a nonempty `areas` list of normalized `[x, y, width, height]` rectangles. XML components use `CAG` elements with `name` and `step` attributes and child `Area` elements with `x`, `y`, `width` and `height` attributes. Each rectangle must fit inside the die.

### Light Training in the Tests workspace

Open **Light Training** from Tests or the recipe overview. Active Region, Reference Die, Focus Wizard, Advanced, Histogram and both Sample Plan entries use the same workspace. **Back** returns one step. The instructions panel shows the legend and any training errors.

For manual training, define a Care Area and complete Fourier Filter Training for the array first. Click **Light Level Training** and select the Care Area. Move the red crosshair to the upper-left corner with the joystick or **Move Stage** and click **Mark**. Mark the lower-right corner the same way. The hatched box shows the selection. Keep the PILO Noise Box inside the filtered array and clear of Page Breaks. If a filtered array is unavailable, select **Advanced > Legacy Light Training**.

Click **Train Light**, review the channel values, then click **Finish** and **End** to apply the results to the selected test. **Cancel** on the main training page returns to Tests and discards the training edits.

### Define Active Regions for focus

1. In **Set Up > Tests**, select the test and set **Focus Mode** to **Active Die**. Open **Light Training > Active Region**. The command is disabled in Median Die and Center Die.
2. The red crosshair starts at the top left of the origin die on first use. Choose **Reference Die** to work on another die. This selection belongs to the test's Light Training settings.
3. Click **New**. Use **Move Stage**, the joystick, the arrow keys or a click in the die to position the upper-left corner. The suggested maximum uses the remaining width and height to the right and bottom edges. It is a geometric estimate in the simulator. Adjust the percentages or drag a smaller rectangle. **Mark** adds the preview to the list. **Cancel** drops a pending preview.
4. Select a rectangle or its table row to highlight it in yellow. Check **Start Point** and **End Point** in microns. **Delete** removes the selected region. **Delete All** clears the definitions and disables their use.
5. Check **Enable** to use the regions for inspection. Clear it to keep the definitions in the recipe without applying them. Click **End** to return to Light Training. After a change, run **Auto Light** or train the light box, then click **Finish** and **End** and save the recipe.

The simulator records the enabled rectangles and reference die in the scan and identifies matching regions for each defect. A focus region does not exclude defects outside it. No physical autofocus or Cougar size calculation runs in the simulator.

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
