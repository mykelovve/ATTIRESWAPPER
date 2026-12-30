# Handoff — continuation after Claude v0.5.4

The owner asked Claude to resume work, fix the clothing auto-fit, fix missing hair, and publish both so the in-app updater delivers them. That is done. This file says what shipped, how it was built and checked, and what is left.

## Unreleased (Claude, 2026-12-30): hair ties and other hair on a cloth shader
- **Report:** Jay White stopped with "Mesh M_Hair has a hair name but a nonhair shader; manual classification required".
- **Cause:** the model has two meshes named `M_Hair`: the hair (`hair_ALPHA`, shader 0x16) and a 455-point hair tie (`h_acce`, cloth shader 0x15). The EDW donor has the same pair, so the donor would have stopped next.
- **Fix** (`_classify_mesh`): a mesh named `M_Hair*` / `S_Hair*` is hair whatever its shader. The base's hair tie is kept, the donor's is left out and named in the log.
- **Base hair material stays byte-identical** (`_restore_base_hair_materials`): maps guessed from file names (`hair_color`, `hair_nrm`) no longer override what the original links or leaves out, and the original is restored even when the exporter fell back to another shader. A link that resolves nowhere is still corrected.
- **Checked:** full swap with the real EDW donor on Windows Blender 5.3.0 under Wine. v0.5.9 stops with the reported message; the fix completes, hair geometry change 0.0, hair, hair tie and BaseModel files unchanged. The base was a renamed copy of the donor pack, not the reporter's own `173_Jay_White`. Also 13 shader cases through the add-on's material code, `blender_hpl_test` 34/34, fit OK, GUI 22 OK. Not tested in game.
- **Wine harness notes:** start Wine with a clean environment (`env -i`), redirect output inside `cmd /c`, use numpy 2.1.3 (newer ones need `crealf`), and delete `_winapi.CopyFile2` so `shutil` falls back.
- **Still stops, on purpose:** base hair and donor clothing using the same material name ("share engine slot").

## v0.5.9 released (Claude, 2026-12-19): keep the base wrestler's own gear
- [v0.5.9](https://github.com/mykelovve/ATTIRESWAPPER/releases/tag/v0.5.9) is the latest release. ZIP SHA-256 `7d67cdc04adf7d47949d4a188e8a46b34774ac9d47d3415a5b76c31c72f4c52a`; source commit `7fb1dce39a4ad60ef6f1011d83f0db8f1d017fd3`.
- **Swap options row "Keep from base"** (`KEEP_FROM_BASE` in the GUI; saved in preferences; all off by default). Job keys: `keep_base_mask`, `mask_in_ring`, `keep_base_arm_gear`, `keep_base_entrance_top`. `_keep_from_base` in `swap_worker.py` turns them into mesh names and leaves out the donor's matching pieces. Matching is by mesh name.
- **Kept entrance hoodie over a donor singlet** (`_wear_under_base_top`): tops that come through become ring only, and a copy of the part below hem + 16 cm stays on in the entrance.
- **Kept mask** (`_keep_mask_head_hide`): reuses the base attire's own head HPL within 3 cm of the mask. Never transfer head masks between different head topologies; that opened holes.
- **Bald bases** no longer stop the swap; the log names head pieces that were left out.
- **Automatic, also without options** (`_gentle_refit`, `_tights_under_socks`): when the two skins match (median under 0.7 cm) but the fit stretched an edge by more than 0.7 cm, the garment goes back to the donor shape and only eases out.
- **Viewer:** one-file `.mtls` models fall back to the local `<material>_color.dds`.
- **Blank buttons fixed:** Formatter's `Pill` does not draw until something configures it, so Create attire swap was a blank 378 x 265 box at launch. `_button` now configures it once.
- Built from the v0.5.8 EXE (previous tag `v0.5.8`). Checks are in `validation/v0.5.9.json`. Not tested in game.
- **Still open:** kneepad "shrink to fit"; in-game checks; an Auto HPL on/off switch was offered but not requested.

## v0.5.8 released (Claude, 2026-12-10): v0.5.6 masks plus fit, material and viewer-hair fixes
- [v0.5.8](https://github.com/mykelovve/ATTIRESWAPPER/releases/tag/v0.5.8) was the previous release. ZIP SHA-256 `d745a74761e7d32184138d07b2f39af9634400e7c0d2088a1f14ae10754cc184`; source commit `2e14c664c509bfbff2cbfb514bbccdae4dc13714`.
- **Masks are back to v0.5.6 behaviour.** v0.5.8 = v0.5.6 + the `claude/hair-preview` work; v0.5.7's `_prune_visible_masks` change and its poke-through addition were reversed (Source/model_check.py equals v0.5.6). v0.5.7 stays a pre-release.
- **The "hair missing in the viewer" issue is solved.** The original renderer shrinks `*_rai` hair maps with averaging, so thin strands fall below its 40% green cut-off and vanish (e.g. `bryandanielson_A0` 142 attire: 11–23% strand coverage at full size, 1–4% after shrinking). `ui_texture_preview.py` now decodes `*_rai` maps itself, point-sampled, and keeps green when it is a crisp mask even at ~10% coverage (sparse hair, beards). Hair files were never wrong.
- **New swap behaviour** (job keys, no GUI controls yet): `unfitted_parts` keeps a garment's donor shape and only eases it out smoothly where the base body comes through (`_ease_out_shallow`); donor clothing without its own `.jmtl` borrows the base attire's same-named material when shader and both map hashes match (`_borrow_base_clothing_materials`); donor `BaseModel/Textures` clothing pictures are shipped; plus `drop_donor_parts`, `ring_and_entrance_parts`, `keep_base_parts`, `strand_chains`.
- Built from the v0.5.6 release EXE with `tools/repackage_exe.py` (previous tag `v0.5.6`); replaced `attire_swapper_gui`, `swap_job`, `swap_worker`, `ui_texture_preview`; 1192 entries verified. Checks: self-test 0.5.8, HPL 28/28, fit OK, GUI 18 OK (1 skipped), the app's `extract_executable` accepts the ZIP; the release workflow's Windows gate. Not tested in game.
- **Still open:** kneepad "shrink to fit" for loose gear; GUI controls for the per-piece job options; in-game checks of the owner's KO, Nigel and Danielson builds.

## Earlier (2026-11-14): v0.5.7 pulled back
- **v0.5.7 is a pre-release on purpose.** It was published, then found to hide too little skin: large skin patches show through the singlet on the owner's JC Mateo (`1300_Rosey`) + Jeff Cobb swap. It was marked pre-release so **Update app offers v0.5.6** (verified for v0.4 and v0.5.5 clients).
- **The v0.5.7 source is tag `v0.5.7`** (main now holds v0.5.8). Its mask pruning (`_prune_visible_masks`: "opaque fabric must lie directly behind along every visible view line") un-hides about 880 body points that should stay hidden. A grazing-angle tweak (start inside the skin, ignore hits within 3 mm) did not change that. Suspect the fabric BVH (Codex's opaque-eligible triangles only) or the far-flesh comparison.
  - **Next v0.5.8:** either revert `_prune_visible_masks` to v0.5.6 behaviour and keep only the poke-through addition, or fix the prune.
  - **Measure before releasing.** Read the masks from the viewer payload: `--build-preview`, then compare `idx['all']` with `idx['0']['tris']` for M_Body. Count both hidden faces with no clothing within 4 cm (holes) and visible skin in front of fabric (poke-through).
- **Open, owner-reported:**
  - **Hair:** in the v0.5.6-app swap (`1300_Rosey_AttireSwap_20261114-094055-5573`), JC Mateo's long hair looked missing in the viewer, although the hair `.jmtl`, textures, `.ycl` and rest geometry are byte-identical to the base. In later swaps the hair shows. Cause not found.
  - **Kneepad size:** the donor kneepad floats far off a thinner base leg. The fit only pushes clothing out; a bounded "shrink to fit" for loose gear is a new feature.


## v0.5.6 released (Claude): v0.5.5 plus the donor-attachment fix
- [v0.5.6](https://github.com/mykelovve/ATTIRESWAPPER/releases/tag/v0.5.6) is the latest release.
  - Built from Codex's published v0.5.5 EXE with `tools/repackage_exe.py` (previous tag `v0.5.5`).
  - ZIP SHA-256 `6052a73505848c7462248f7e4a75d9f559ea56ef0dae382d2a3747b87f00a4e2`.
- **Coordination note.** Claude and Codex both produced a "v0.5.5". Codex's was published first and is kept. Claude's unpublished v0.5.5 commits are not on GitHub; this release re-applies only the attachment fix on top of Codex's main.
- **Fix.** `_copy_attachments` no longer raises "Donor attachments use missing base bones". Donor `ap_*` points constrained to bones the base lacks (usually the donor's own hair bones, e.g. `Hair_b04_06` on Jeff Cobb `1188_Jeff_Cobb_Gold`) are left out with a log warning; nothing is rebound.
- **Checked.**
  - The Windows release gate passed in CI.
  - Locally: self-test 0.5.6; `blender_hpl_test` 28/28; `test_gui_workflow` 18 OK (1 skipped); fit test 12/12; real v0.5.5 → v0.5.6 in-app update.
  - The JC Mateo (`1300_Rosey`) + Jeff Cobb swap completes with the base hair untouched.
- **Note.** On that swap, Claude's `model_check.py` flags about 500 "skin showing through" points with Codex's more conservative masks (106 with Claude's earlier masks). The two mask philosophies should be reconciled after the owner checks in game.


## v0.5.5 released
[Download v0.5.5](https://github.com/mykelovve/ATTIRESWAPPER/releases/tag/v0.5.5). The complete public ZIP SHA256 is `08ae926bc04fc420448cbe5d425a8459e411d76687e26225c64a3d0dea01af91`. Matching source/tag: `b1fba8555d073eb10e95de05e88d9a85eb8d6a97`. Native Windows runtime, original-theme Tk controls and workflow tests passed in run43458859010. The public ZIP and server digest were verified.

### Continuation changes
The owner resumed attire replacement work. Preserve all v0.5.4 features: Check Model, donor-beard exclusion, no-J_Hair support, travel-limit tolerance, unsupported cage removal and far-side limb protection.

The continuation adds conservative body-triangle coverage and material opacity checks. All masks, including authored ones, are checked against the fitted clothing; stale masks are cleared before regeneration. Donor-index reuse requires an identical native BaseModel file, including its index/remap domain. The v0.5.4 visibility pruning still runs, using the same eligible clothing surfaces as coverage generation.

Cancel, accurate per-action status and Blender4.4/4.3 preference are added. Automatic model checks use the owned process lifecycle so cancellation does not leave them running. Logs and existing outputs are retained.

Build from the verified v0.5.4 EXE with Python3.14 and previous tag v0.5.4. The original renderer/theme, native add-on, entry script and unrelated modules stay unchanged. The release workflow checks the sealed EXE and original-theme UI on Windows, then publishes only if those checks pass. Check workflow artifacts for actual validation results. Model-specific in-game validation remains required; rest-pose probes are not an all-animation guarantee.

## Owner rule for porting (do not break)
The base model's hair stays **exactly** the same: geometry, textures and material files. Do not touch it. The only thing carried over for it is its physics: the base attire's `.ycl`, unchanged.

## Latest: v0.5.1 (base hair untouched)
- [v0.5.1](https://github.com/mykelovve/ATTIRESWAPPER/releases/tag/v0.5.1) is the latest stable release.
  - Tag commit: `e2fd482103eb39aaae9c5a6f2f2dfc55ed527a40`.
  - ZIP SHA-256 `c19f40949cb61e7aa3d400fe1816020409fcb228d02010ca5b2e3aafe5730edb`, 81,701,851 bytes.
  - EXE SHA-256 `ea4cac878a253287c1755589cceb320bb17a40f5f6c752431dae911acc244053`.
  - Built with `tools/repackage_exe.py` from the v0.5.0 EXE, using `v0.5.0` as the previous tag.
- **Bug fixed.** The exporter regenerated preserved hair `.jmtl` files without their `*_flow`/`*_rai` texture links, so hair went missing or see-through in game. That covers Speedball/Bailey's back hair (`M_Hair`, `hair_ALPHA`) and Swerve's hair. Present in v0.3–v0.5.
  - The viewer did not show the bug because it reads DDS files by name.
- **Fix** (`_restore_base_hair_materials` in `swap_worker.py`): for every base-hair material, ship the base attire's own `.jmtl` byte for byte. It is used only when its shader matches and every texture it references is shipped. The references stay valid because the output keeps the base character and attire folder names.
- **`.ycl`:** copied unchanged from the base attire when it exists. The base Bailey (United Empire) attire has none, so none is added and the log says so. When the donor's clothing differs from the base attire's, the copied `.ycl` also describes the base attire's clothing cages, so check clothing physics in game.
- **Checked on native Windows:**
  - Self-test reports 0.5.1.
  - Swerve and Bailey swaps: every hair `.jmtl` identical to the base's, hair geometry change 0.0, Swerve `.ycl` byte-identical.
  - The bundled worker equals the tested worker.
  - A real v0.5 → v0.5.1 in-app update passed its health check.
  - Live: v0.4 and v0.5 both see 0.5.1, and the public download equals the tested EXE.
  - The owner's test swaps are in `Documents/Mykelovve Attire Swaps/*-v051`.

## v0.5.4 released: Check model, no donor beards, no stray cages
- [v0.5.4](https://github.com/mykelovve/ATTIRESWAPPER/releases/tag/v0.5.4) is the latest release.
  - Tag commit: `88d41a5`.
  - ZIP SHA-256 `f69c775cc8249c2600bfd658a63fcaa1aca23e71715ee28dd8328148e3450e1d`.
- **Check model.** New `Source/model_check.py` (run by Blender; bundled as `assets\helpers\model_check.py`, added by `tools/repackage_exe.py`).
  - GUI sidebar section "CHECK MODEL": Check base, Check donor, Check result, Check any model.
  - Every finished swap is checked automatically and the results go to the log.
  - Checks cover: model version; BaseModel body/head; hair and facial-hair meshes; J_Hair; hair `.jmtl` texture links; `.ycl` cages vs the model's `S_` cages; skin showing through the clothing and hide-mask holes per ring/entrance; and, for swap results, base preservation and the excluded donor hair.
- **Owner's Callum Newman fixes:**
  - Facial-hair names (`M_Combinations`, Beard, ...) are classified as hair, so a donor's beard is left out.
  - Donor `S_` cages not driven by the outgoing `.ycl` are dropped; `S_Jacket` had rendered as a black band around the arm.
  - The donor's own HPL is now pruned for visible points (hand hole).
  - `_fabric_behind` / `_skin_poking_out` ignore fabric beyond the far side of a limb.
- **Known:**
  - The entry script's `--tk-dpi-self-test` still asserts the v0.4 version string after building the UI (same in v0.5.3). Fixing it needs the `gmf_gui` entry source, which is not in `Source/`.
  - Check reports about 50–150 "skin showing through" points even on untouched original models; tune the thresholds if they prove noisy in game.

## v0.5.3 released: no-J_Hair bases and mask double-check
- [v0.5.3](https://github.com/mykelovve/ATTIRESWAPPER/releases/tag/v0.5.3) is the latest release.
  - Tag commit: `c5e934f`.
  - ZIP SHA-256 `843f171665b6fd18071a9dce6d784f4cc4579891da362ac8fd86f732299201fe`.
  - Built from the v0.5.2 EXE.
- **Bases without J_Hair** (for example the MJF port in the Carlito slot): the worker no longer aborts. `merge_helpers.make_export_bundle` skips the hair-bone graft when the base attire rig has no `J_Hair`; the export rig is a copy of that rig anyway. Hair meshes are preserved.
- **Fit:** first-pass moves are clamped, and the travel guard allows 1e-3 cm of float rounding. This fixes "a fitted vertex exceeded the travel limit".
- **Mask generation** (`_generate_hpl`):
  - Coverage needs a hit along the normal within 2.5 cm, plus at least 3 of 4 angled rays.
  - The inward ray (4 cm) and the poke rule (nearest same-facing clothing straight behind the skin, `offset·face_normal > .9`) mark "poked" skin.
  - Erosion, pinhole close, and an enclosed-sliver fill (clothing within 3 cm of 80% of the island).
  - Final double-check: any hidden, non-poked point visible from one of 49 outward directions (not blocked by clothing or the body) is un-hidden.
  - The owner's MJF screenshots had ring-mode holes on the shoulder, chest and side, plus holes at the collar and the right-hand wrap. They now measure 0 visible hidden points at the right hand, wrist and neck.
- **Open:** the owner saw jacket clipping on the very first Swerve swap (Swerve '26 onto itself). Ask where it clips; not investigated.

## v0.5.2 released: body hide-masks (skin no longer shows through clothing)
- [v0.5.2](https://github.com/mykelovve/ATTIRESWAPPER/releases/tag/v0.5.2) is the latest release.
  - Tag commit: `5491ae76546bee91a8d0e3433c1f02b0309d124b`.
  - ZIP SHA-256 `326d3838c8d08836e7e6a05a7b53bde91427a2a26783cb06a68dac7fa781277b`.
  - Built from the v0.5.1 EXE with `tools/repackage_exe.py`.
- **Cause.** The new attire had no HPL body masks, so the body drew through tight clothes.
- **Fix** (`_body_hide_masks` in `swap_worker.py`):
  - Uses the donor attire's own HPL when the donor BaseModel's M_Body/M_Head vertex counts equal the base's.
  - Otherwise generates `HPL_Ring` / `HPL_Entrance` groups on the base body reference: a vertex is masked when the clothing is within 2.5 cm along its normal or 4 cm behind it, using ring- or entrance-visible clothing (`appearance_flag` bit 1 = entrance only, bit 2 = ring only), with one-ring erosion at edges.
  - The exporter embeds the masks; BaseModel files and base hair stay untouched.
- **Checked:**
  - Swerve (JOEMASHUPS '25 base + '26 promo): 192 KB HPL embedded; the preview shows the top and pants solid.
  - Speedball (GRANDSLAM base): masks generated, hair change 0.0, `.ycl` copied.
  - Real v0.5.1 → v0.5.2 in-app update passed; the live updater sees 0.5.2 from v0.4 and v0.5.1.
- **Next:** in-game check. If edges show skin in poses, tune the 2.5/4 cm distances or the erosion. A few small specks remain on the Swerve pants in the preview.

## Speedball (Mike Bailey): use the GRANDSLAM base
- **Which base works.** The owner's working Speedball port, with hair and body fine in game, is `discovery\DISCOVERY CHARACTERS UPDATEDE 2\Characters\1169_Mike_Bailey_GRANDSLAM`.
  - Its `Attire` ships `Attire.ycl` (cages `S_Hair`, `S_Jacket`), `Attire.hpl` and `Attire.mtls`.
  - `discovery\Swervetest\...\1169_Mike_Bailey_United_Empire` has the same `baseModel.mcd` and identical hair meshes, but no `.ycl` or `.hpl`. It looks like an earlier swap output. Do not use it as a base.
- **Swap run with GRANDSLAM as base** (donor `mike_bailey'26 By ED\Alt_Attire`, v0.5.1 worker, Blender 4.4): succeeded.
  - Base hair untouched: 4 `.jmtl` files byte-identical, geometry change 0.0.
  - GRANDSLAM `Attire.ycl` copied unchanged.
  - Output: `Documents\Mykelovve Attire Swaps\1169_Mike_Bailey_GRANDSLAM_AttireSwap_20261112-215152-v051`.
- **Open risk.** The copied `.ycl` also holds physics for GRANDSLAM's own `S_Jacket` cage (382 vertices). The donor clothing has its own, different `S_Jacket` (152 vertices). If the jacket glitches in game, the `.ycl` needs only its `S_Hair` section kept, or the donor cage needs its own physics. That needs YCL format work; the add-on has no YCL writer.
  - The `.ycl` lists cage names (`S_*`), collider joints (`J_*_Col*`) and hair bone chains (`Hair_b..`).
- **HPL not carried over.** `Attire.hpl` (the body hide-mask) belongs to GRANDSLAM's clothing, so the swap does not copy it.

## Released (v0.5.0)
- [v0.5.0](https://github.com/mykelovve/ATTIRESWAPPER/releases/tag/v0.5.0) is the latest stable release.
  - Tag commit: `c43930636878559881ae1e0b293df0c2fdd8a8e9`.
  - `Mykelovve_Attire_Swapper_v0.5_Portable.zip`: 81,696,655 bytes, SHA-256 `8693cbd1c48306f26ac990e84537fda5164e7a212109a9babbc673db09777fe3`.
  - EXE SHA-256 `b69dde45917df2359fd9ccfacaaa7ebefdbaf28ce9fec6e78e5cf5dc7c5439a9`.
- Published through the existing **Publish portable release** workflow. The public download, GitHub asset digest and `SHA256SUMS.txt` agree, and the temporary `release-input/v0.5.0` branch was deleted.
- `Source/` on the tag matches the build. `main` after the tag adds only docs, `tools/` and `validation/v0.5.0.json`.

## What changed in v0.5 (Source)
- **`fit_helpers.py`:**
  - No vertex travels more than `max_displacement`. Vertices that would need more are tapered, or left alone if they are 2× the limit deep, along with the surface samples touching them.
  - Each garment is repaired partially instead of being rejected, and reports `fully_resolved`, `unresolved_inside_vertices`, `tapered_vertices` and `deep_interior_vertices`.
  - Interior items (≥80% inside, median depth beyond the limit) are left unchanged.
  - `strict=True` keeps the old all-or-nothing behaviour.
- **`garment_fit.py`:** shape-keyed garments are fitted, with every key offset like Basis. Cap handling is unchanged.
- **`swap_worker.py`:** fit statuses are now `applied`, `applied_partial` (with a log warning) or `interior_item_unchanged`.
- **`attire_swapper_gui.py`:** `APP_VERSION = "0.5"` only.
- **`tests/blender_fit_test.py`:** a synthetic regression test that needs no game files.

## How the EXE was built (repeatable without the private build machine)
`tools/repackage_exe.py` rebuilds a release EXE from the previous sealed release EXE plus git source. `tools/pyi_archive.py` reads and writes the PyInstaller 6 onefile archive and PYZ. Python 3.14 is required, to match the bundled `python314.dll`.

- It replaces only the `Source/*.py` modules that changed, both as bundled `assets\helpers\*.py` and as compiled PYZ modules.
- Every other entry (runtime, renderer, WWE2K_MDL add-on, `gmf_gui` entry script) stays byte-identical.
- It verifies every entry after writing.
- The method reproduces v0.4's compiled code objects exactly from v0.4 source.

Command used:
`py -3.14 -I tools/repackage_exe.py <repo> c439306... <v0.4 exe> Mykelovve_Attire_Swapper_v0.5.exe v0.4.0`

For v0.6, use the v0.5 EXE as the base and `v0.5.0` as the previous tag.

The EXE entry script `gmf_gui` (not in `Source/`) handles `--apply-update` (it calls `app_updater.apply_update`) and the Tk self-tests.

## Checks run (native Windows 11; details in `validation/v0.5.0.json`)
- **Build integrity:** all 1,191 archive entries verified.
- **`--self-test`:** passed with version 0.5 and 19 valid PNGs.
- **Full swaps** in Blender 4.4 using the add-on and worker extracted from the v0.5 EXE:
  - Swerve (same character) and Bailey (different donor pack) both succeeded.
  - Base models are byte-identical, and source folders have unchanged files and sizes.
  - Results are in the owner's `Documents/Mykelovve Attire Swaps/*-v05` folders.
- **Previews:** v0.5 previews of both results are valid, with no missing pictures.
- **Real in-app update v0.4 → v0.5:** the v0.4 installer helper replaced a running v0.4 copy, kept a verified backup, relaunched v0.5, and passed the health check with no rollback.
- **Live update check:** v0.4 sees v0.5.0, downloads and verifies it, and gets the exact tested EXE. v0.5 sees no update.
- **Regression test:** `tests/blender_fit_test.py` passed 12/12 on Blender 4.4 and 5.2.

## Visual finding (owner's Swerve screenshot)
In the same viewer, the **original unswapped Swerve mod** shows a bare belly, thigh gaps and a shin hole, exactly like the owner's v0.4 swap. That skin comes from the source mod, not from the swap.

The v0.5 swap covers the belly and shin, and most of the hips. Two upper-thigh patches and two small hem patches remain. These are the 134 pants and 51 top vertices 2–13 cm inside the body, which the 2 cm limit cannot reach.

The viewer states it reads hidden skin the way the game does. The result has not been checked in game.

## What is left (priority order)
1. **In-game check** of the `-v051` Swerve and Bailey swaps in WWE 2K26: hair, including the back of Speedball's hair, plus hair and clothing physics.
   - If Speedball's back hair still misbehaves in game, the likely cause is physics. His base attire ships no `.ycl`, so ask the owner where his working hair physics comes from. Never alter the base hair to compensate.
2. **Remaining deep penetration on tight garments.**
   - Option A: a per-garment larger limit with smooth falloff.
   - Option B: when base and donor are the same character, keep the mod's authored offset rather than forcing clearance.
   - Option C: write HPL hide-masks for body polygons fully covered by donor clothing. The exporter runs with `export_hpl=False`, and the worker strips `HPL_` groups from the base reference.
3. **Cross-character swaps:** the export rig is a copy of the base attire rig, so donor-only bones (coat tails, accessories) are missing. `validate_export_bundle` and `_copy_attachments` will stop the job. Not yet reproduced.
4. **Blender version:** `discover_blender()` picks the newest install (5.2 on the owner's PC). Prefer 4.3/4.4 and warn about untested versions.
5. **GUI:**
   - No Cancel button for a running swap.
   - The status keeps saying "draft created" after later failures.
   - Staging and temp folders accumulate.
6. **Speedball screenshots** (robe green in game but black in the preview; hair through the headband): preview shading and hair fit. Not addressed.
7. **Owner's PC:** a leftover hidden folder `.Swerve Strickland '26 - Promo Attire_AttireSwap_20261112-200410-fixedfit.staging-75439ead08` in `Documents/Mykelovve Attire Swaps`, from an interrupted test run, is safe to delete.

## Release policy
Unchanged; see `docs/CLAUDE_HANDOFF.md`. Ship every update with matching `Source/`, a tag on that source commit, the portable ZIP in GitHub Releases, an agreeing `SHA256SUMS.txt`, and a verified public download.

No game files, model assets or personal reports are included in this repository.
