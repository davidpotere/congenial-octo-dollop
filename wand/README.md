# wand: light and colour balancing with a pick-and-say review loop

Smooth light and colour changes only. No sharpening, retouching or invented detail.
Runs entirely on your computer, never changes the input folder, and keeps photos out of git.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```
```bash
.venv/bin/python wand.py start CLEANED_FOLDER WORK_FOLDER
```
```bash
.venv/bin/python wand.py review WORK_FOLDER
```
```bash
.venv/bin/python wand.py next WORK_FOLDER
```
```bash
.venv/bin/python wand.py apply WORK_FOLDER CLEANED_FOLDER FINAL_FOLDER
```

`start` makes four looks per photo. In `review`, pick one and dictate a note ("too orange, a bit
brighter"). `next` finds the centre of your picks, applies your notes and makes a tighter round.
`apply` writes full-size finals: your own pick where you reviewed a photo, the profile elsewhere.

**Input:** use the cleaned stage *before* any "enhanced" look, or the effect is applied twice.

**Dictation:** use the computer's own dictation in the notes box. The page itself records nothing.

## What Apple's wand does, as far as is public

| Source | Finding |
|---|---|
| [Core Image guide](https://developer.apple.com/library/archive/documentation/GraphicsImaging/Conceptual/CoreImaging/ci_autoadjustment/ci_autoadjustmentSAVE.html) (2016) | Reads the histogram, faces and metadata, then sets: face balance (skin tone), vibrance (protects skin), tone curve (contrast), highlight/shadow |
| [photohack](https://github.com/neilpa/photohack) (reverse-engineered) | Photos stores edits as separate light, colour and white-balance groups, each with its own `auto` flag. White balance can be keyed to grey, faces or temperature |
| [Photos guide](https://support.apple.com/guide/photos/pht806aea6a6/mac) | Light, Color and Black & White have separate Auto buttons. Brilliance adds no saturation |
| [Cult of Mac](https://www.cultofmac.com/how-to/fix-iphone-xs-flat-photos) (2019), [Apple Community](https://discussions.apple.com/thread/255179477) (search summary only) | Complaints: orange faces, over-saturated greens. Workaround: keep the light part, turn colour down |

The exact Photos algorithm is unpublished, and a
[developer thread](https://developer.apple.com/forums/thread/765987) (search summary only) says the
Core Image version does not match the Photos button. "Apple auto" here is the Core Image version.

## Open options considered

- [Image-Adaptive-3DLUT](https://github.com/HuiZeng/Image-Adaptive-3DLUT) (Apache 2.0): learned from
  [professional retouches](https://data.csail.mit.edu/graphics/fivek/) (dataset is research-only) of
  modern camera files, not faded prints, and it can't respond to "a bit less warm". Not used.
- Used instead: measured, adjustable steps with OpenCV, grouped the way Photos groups them.
