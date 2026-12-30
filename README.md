# Mykelovve Attire Swapper

Windows attire swapping and a textured 3D model viewer for WWE 2K26.

## Download

Get the Windows portable ZIP from [Releases](../../releases/latest), extract it, and run the included EXE. Python is included. Viewing models does not require Blender.

Current release: **v0.5.10 Preview**. v0.4 and later install it from **Update app**. Install this ZIP once by hand if you have v0.3 or earlier; those versions cannot install updates themselves.

## Updates

Both **Update app** buttons now check this repository, download and verify the latest stable portable ZIP, then install and restart inside the app. Keep the EXE in a writable folder. The installer waits for running model work, preserves preferences and model folders, and keeps a previous-EXE backup with rollback if startup fails. No website or separate Python is needed.

## Choose your models

1. Select a complete character as **Base model**. It must contain `BaseModel` and an attire; its body, head, hair and beard are retained.
2. Select the clothing source as **Attire donor**. A full character or an attire-only Promo pack can be used.
3. Choose a fresh output folder and a compatible Windows `blender.exe`, then create and inspect the draft.

You can select an extracted pack, a `Characters` folder, a character root, or a `BaseModel`/attire subfolder. Nested wrapper folders are detected. If several characters or model files exist, select the intended one explicitly.

Keep `.mdl` and `.mcd` filenames intact. v0.3 recognizes both formats and validates the actual model header. Creating swaps targets WWE 2K26 model version47; port older-game files with Model Formatter first. Blender4.3.2 was tested.

## Viewer

Drag to rotate, right-drag to pan, and scroll to zoom. Ring, Entrance, Standing, Arms up, Flex and Open mouth use the original Formatter viewer engine. Base, donor and result previews are available from the sidebar.

## v0.5.10 keep-from-base finds more pieces

- **Keep from base** now checks each piece's name and its material names before saying a piece is missing. It also finds masks named `M_Undermask`, masks saved as head accessories whose material is called mask, and 2K arm accessories (`M_L_A_Acce`, `M_R_A_Acce`) as elbow pads or armbands.
- When a piece still is not found, the swap log lists the base attire's pieces and their materials, so you can see what it has.
- **Donor materials kept:** the donor's own clothing materials are shipped as the author made them (shine, roughness, see-through cut-outs, two-sided cloth), with only their texture references pointed at the new folder. Before, they were rewritten from a plain template, which could make shoes look see-through or a shirt the wrong shade in game.
- **3D preview look:** the preview now matches the Profile Editor style, with a lit backdrop behind the model. Rotating, zooming and every button work as before.
- **Trunks and tights on matching bodies:** fabric the donor tucked under its own skin stays tucked. A dark waistband hidden under the belly no longer shows as a black band around the waist, and crotch fabric that sat under the donor's skin is no longer pushed out into a bulge.
- **Shoe soles:** bare feet no longer show through as specks on the bottom of shoes. Skin lying right on a sole, a hair above or below it, is now hidden.
- **See-through cloth in the 3D preview:** cloth the author flagged as see-through but whose picture is solid (a T-shirt, a frayed denim vest) now draws solid, so the back of a jacket no longer shows through the shirt.
- **Attire physics comes with the attire:** when both attires have a physics file (.ycl), the swap writes one that keeps the base hair physics byte for byte and adds the donor's clothing physics (jackets, scarves, belts, fringe). When only the donor has one, it is copied as is. A cloth piece whose mesh changed vertex count, or that uses a part of the format not yet mapped, is left static and named in the warnings. Check moving cloth in game.
- **Bases with mislabelled meshes** (a head stored as `M_Body`, or a second `M_Head`) no longer stop the swap. The real body and head are found by their object names; skin hiding is skipped on a mesh whose stored name would point the game at the wrong one.
- **Mouthguards** stay where the donor put them instead of being eased out of the mouth.
- **Tights that hug:** a job can list garments in `hug_parts` (for example `M_Tights`) to pull loose inner fabric to about 4 mm off the skin; folded parts such as waistbands follow. Fabric under boots, socks and knee or shin pads stays where it is, so tights no longer poke through boots.
- **Old trunks painted on the body:** some bases have their old trunks painted onto the body picture (black under black trunks). When the new attire sits lower, that paint showed as a black band at the waist. The swap now covers the paint that shows with the skin around it, in the output copy of the body picture only. Tattoos are left alone: only solid paint under the old ring gear is touched. The report lists the change; turn it off with `repaint_old_attire_skin: false` in a job.
- **Bases without legs:** when the base body is only an upper body (the legs came with the old attire), boots and pants keep the donor's shape instead of being dragged up to the nearest skin.
- **Hair ties** filed with the hair (a hair-named piece with a gear material) go with the base hair instead of stopping the swap.
- **Tucked edges:** a waistband edge the donor tucked under its skin stays as deep under the base skin.
- **No dents in trunks and pants:** on a base whose seat or legs are shaped differently, fitting could pull a strip of fabric past the fabric beside it (a dent in the back of the trunks). The fit's moves are now blended across the garment, so the fabric follows smoothly; the donor's own shape and details are kept and nothing comes closer to the skin.

## v0.5.9 keep the base wrestler's own gear

- **Keep from base** (under **Swap options**, all off by default): keep the base model's own **mask**, **wear the mask in the ring too**, keep its **wristbands + elbow pads**, and keep its **entrance jacket / hoodie**. The donor's matching pieces are left out. Kept pieces are not reshaped.
- **Hoodie over a singlet:** when the donor's singlet would come through the kept hoodie, the singlet shows in the ring and only its lowest part stays on under the hoodie in the entrance.
- **Bald wrestlers** can now be the base model. Before, the swap stopped because it found no hair.
- **Masks:** a kept mask reuses the base attire's own head hide-mask when it has one, so ears do not poke through.
- **Legs:** when the two bodies match, tights, socks, boots and pads keep their own shape instead of being bent by the fit, and tights stay under socks.
- **Swap screen:** **Create attire swap** and **Swap options** draw at their right size as soon as the app opens, so the log and options fit in the window.
- **Viewer:** models with a one-file `.mtls` material library show their skin and clothing pictures instead of gray.

## v0.5.8 hair shows in the viewer, smoother clothing

- **Viewer hair:** short hair, fringes and beards no longer vanish in the 3D viewer. Thin strands were lost when hair pictures were shrunk; they are now kept, including hair whose strands live in the red or blue channel. The hair files were never changed; only the viewer was wrong.
- **Shirts:** a shirt can keep its smooth donor shape and only ease out, as one smooth lift, where a bigger base body comes through it. No more lumps over abs and chest.
- **Materials:** donor clothing that ships no material of its own uses the base attire's same-named cloth material, so it no longer looks see-through in game. Donor clothing pictures stored in the donor's `BaseModel` are included.
- **Fit:** donor singlets fit bigger bodies while tucked panels stay hidden; crumpled small pieces are refit in one smooth move; hand tapes stay on the knuckles and the base hand tape is used when both attires tape the same hands; jacket collars stay tucked under scarves and cuffs sit over the tape.
- The v0.5.7 pre-release mask change (which showed skin through singlets) is not included; masks work as in v0.5.6.

## v0.5.6 donor attachments on missing bones

- A swap no longer stops with "Donor attachments use missing base bones". Donor attachment points tied to bones the base does not have (usually the donor's own hair, for example `Hair_b04_06`) are left out and listed in the log; nothing is rebound to another bone. Everything in v0.5.5 is unchanged.

## v0.5.5 mask edges and swap controls

Masks now require coverage across every incident body triangle, using vertex, edge and interior probes. Authored masks are checked against the fitted clothing too, and old assignments are cleared first. This addresses holes outside narrow straps and uncovered head regions. Donor native-index masks require byte-identical BaseModel files; matching vertex counts alone is insufficient.

Transparent or unverified-opacity faces, mouthguards and fit-identified interior items do not hide skin. Claude's far-side limb guard and final visibility check remain in place. Coverage is sampled in the rest pose; recreate the swap after updating and inspect it in game.

**Cancel swap** stops the owned worker, including the automatic checker, while retaining logs, unfinished output and prior completed swaps. Status reflects the current action's actual success or failure. Blender discovery prefers4.4/4.3 over5.x. Publishing now requires sealed-runtime, original-theme UI and workflow checks on a Windows runner before stable release.

## v0.5.4 Check model, no donor beards

**Check model** (sidebar): **Check base**, **Check donor**, **Check result** and **Check any model** examine a model in Blender and list findings in plain words: hair and beard meshes, hair materials missing their texture links, the `.ycl` physics file and its cages, skin showing through the clothing, and hide-mask holes. A finished swap is checked automatically, and the check also confirms the base body and hair were not changed.

- A donor's beard (`M_Combinations` and other facial-hair meshes) is no longer added on top of the base face.
- A donor physics cage that the outgoing `.ycl` does not drive (it would show as a black band, for example around an arm) is left out.
- Every body hide-mask, including a donor's own, is double-checked so it never opens a hole; fabric on the far side of a thin limb no longer counts as covering skin.

## v0.5.3 fixes

- Bases whose attire rig has no hair bones (for example Carlito-slot ports) no longer stop with "Base attire rig has no J_Hair subtree". Their hair meshes are still kept untouched.
- A rounding error that could stop a swap with "a fitted vertex exceeded the travel limit" is fixed.
- Body hide-masks also cover skin that pokes out through clothing sitting deep inside the body, and close pinholes. The face is never masked this way.
- Every hidden skin point is double-checked from 49 viewing directions. If any direction can see it from outside (collar edges, wrap fringes, garment openings), it stays visible, so masks never open holes. Skin poking out through fabric stays hidden, because the fabric behind it shows instead.

## v0.5.2 no skin through clothing

Swaps now include body hide-masks (HPL), so the body no longer shows through the new clothing. When the donor pack's body matches the base, the donor attire's own masks are used; otherwise the masks are generated from what the donor clothing covers, separately for ring and entrance gear, and trimmed back one vertex at garment edges so no holes open. Only the new attire carries the masks: BaseModel files and the base hair are still shipped untouched.

## v0.5.1 base hair kept exactly

The base model's hair now ships completely untouched. Its geometry and textures were already kept; v0.5.1 also ships the base attire's own hair material files byte for byte. Earlier versions regenerated them without their flow and root (`*_flow`, `*_rai`) texture links, which made hair (for example the back of a mullet) missing or see-through in game. The base attire's `.ycl` hair physics file is carried over unchanged when the base attire has one; otherwise no physics file is added and the log says so.

## v0.5 clothing fit

Automatic fitting no longer rejects whole garments. No vertex moves more than the garment's limit (2 cm; 3.7 cm for jackets and tights). Vertices that would need more are tapered or left in place, and the rest of the garment is still repaired. The swap log names any garment that still has geometry inside the body, with its deepest remaining point, so you know what to inspect.

- Mouthguards and other items that sit inside the body by design are recognized and left unchanged.
- Garments with shape keys are fitted; every key receives the same offset, so key shapes are preserved.
- The body, head, hair and source files are still never changed.

On the tested Swerve swap, vertices inside the body dropped from 1064 to 134 (pants), 584 to 51 (top) and 44 to 2 (shoes). Some deep penetration can remain; swaps are still drafts to inspect in the viewer and in game. `tests/blender_fit_test.py` checks the fit without game files. See `validation/v0.5.0.json`.

## Retained v0.4 preview fixes

When a renamed character folder breaks stored material paths, the viewer resolves unique local material and color DDS files. This restores body and head images for the tested packs while preserving the source game files. Missing or ambiguous images are reported. Preview shading can still differ from the game.

The frozen application passed both Update button callbacks without opening a browser, 22 updater transaction and rejection cases, an actual public release download, and installer/relaunch/health checks. MCD and MDL previews each embedded 19 PNGs; body and head images matched their source DDS files. The original 503 renderer/theme modules and the v0.3 model loader and swap worker are preserved. See `validation/v0.4.0.json` for evidence and testing limits. Windows runtime checks ran under Wine; native Windows visual testing was not repeated.

## Retained v0.3 loading fixes

- MCD and bare MDL recognition, including case-insensitive filenames.
- Nested pack and inner-folder discovery.
- Explicit choices for multiple characters or attire files.
- Attire-only donor support and a specific diagnostic when the selected base lacks its body files.
- A read-only preview adapter that preserves the source models and their texture paths.

The packaged runtime, Tk callbacks, a real MDL47 textured preview and a complete Blender worker job passed. The workflow preserved all185 source input files. Matching checks and file hashes are in `validation/v0.3.0.json` and the release assets.

Automatic swap results are drafts. Inspect the fit and test in game. Live cloth/hair physics and character-specific mesh or mask repairs are separate work; skeletal previews do not simulate YCL physics.

## Source and credits

`Source/` contains the application-layer source matching the portable build. Rebuilding also requires the original Formatter runtime and model add-on resources used by the package; those resources are not duplicated in this source tree.

## Release policy

Every Swapper update is published here with its matching `Source/` files, a version tag pointing to that source commit, a downloadable portable ZIP in GitHub Releases, and `SHA256SUMS.txt`. A build is released only after the public download and its complete SHA256 hash are verified. The in-app updater reads the latest stable GitHub Release from this repository.

The manual **Publish portable release** workflow checks the sealed ZIP, its source hashes and the uploaded asset digests before publishing. Its temporary `release-input/<tag>` branch carries the prebuilt package without adding binaries to the main source history, and is removed after download verification. Original model/game assets and personal swap reports are not published in this source tree.

The original Formatter theme and renderer are retained. 3D viewer attribution: **WWE2K_MDL / PWM Mods**. See [third-party notices](THIRD_PARTY_NOTICES.md).
