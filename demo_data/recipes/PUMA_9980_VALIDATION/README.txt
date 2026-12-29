PUMA_9980_VALIDATION

This directory belongs to the bundled full-workflow validation recipe.
It contains simulated data only and is not tied to production equipment.

Recipe contents:
- 300 mm patterned wafer, 180 degree orientation
- two-site alignment and 433 complete die matched in silicon_wafer.jpg
- Test 1 with Fourier filtering, NP Design, Active Die and PILO Extended
- Test 2 with direct illumination, NP Image and Legacy Extended
- photo-based crops, segmentation, sample plans, sensitivity, Venn and clustering
- run setup for lot PUMA_DEMO_LOT, wafer W01
- bundled KLARF defect data for Review demonstrations

Open Local Recipes and select PUMA_9980_VALIDATION.

The 300 mm scale is assumed. The 58 x 66 pixel die crops are enlarged for
display. RGB planes stand in for detector channels. The design, thresholds,
focus, optical settings and defect calls are simulator data only.

Run scripts/update_photo_demo.py to verify both slots in a temporary library.
Use --install to back up and replace the designated local validation recipe
and its component bundle. Keep the external Images directory with the recipe.
