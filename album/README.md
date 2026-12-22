# Album: digital first, print later

One `album.yaml` describes the book. From it you build a digital edition now, and files sized for a print shop later, without redoing the layout. Everything runs on your own computer and the photo folder is only read. **This repo is public: keep photos and album projects outside it** (`init` refuses to create one here).

## Workflow

```bash
python3 -m venv ~/album-venv && ~/album-venv/bin/pip install -r album/requirements.txt
```

1. **Choose.** Copy the wedding pictures you want from the restored masters into one folder. Around 40 to 70 photos makes a 30 to 40 page book.
2. **Draft.** This writes `album.yaml` and `contact.html`, a sheet of every photo with its filename. Photos start in filename order, so expect to reorder them.

   ```bash
   ~/album-venv/bin/python album/album.py init ~/Desktop/WeddingPicks ~/Desktop/WeddingAlbum
   ```
3. **Arrange.** Edit `album.yaml`, then build and look. In the viewer, press `n` to show filenames.

   ```bash
   ~/album-venv/bin/python album/album.py build ~/Desktop/WeddingAlbum
   ```

   You get `output/digital/album.html` (one file that opens in any browser, offline) and `album.pdf`.
4. **Check for print.** Lists missing photos, page-count limits, and photos too small for their size on the page.

   ```bash
   ~/album-venv/bin/python album/album.py check ~/Desktop/WeddingAlbum
   ```
5. **Print.** Build with `--target printique` (10×10"), `printique12` (12×12"), `milk` or `prestophoto`, upload, and check the shop's preview before paying.

## Looks

Set `look:` at the top of `album.yaml`. To see your own pages in all three, run `album.py looks PROJECT` and open `output/looks/`.

| `look` | Pages | Suits |
|---|---|---|
| `gallery` | Soft white, wide margins, small serif captions | Any paper; the most timeless |
| `keepsake` | Near-black, prints with white borders and paper corners, handwritten captions | Small or lower-resolution old prints |
| `story` | Photos run off the page edge, large headings, plain captions | Sharp photos and a book with chapters |

Override any single setting (`background`, `ink`, `cover`, `cover_ink`, `font`, `margin`, ...) the same way. Bundled fonts are under the SIL Open Font License.

## Page kinds

```yaml
pages:
- text: "Title\n\nPlace and date"
- photos: [a.jpg, b.jpg]        # 1 to 6 on a page, never cropped
  caption: On the church steps
- bleed: c.jpg                  # fills one page, cropped square
  focus: [0.5, 0.3]             # what to keep: left-right, top-bottom
- spread: d.jpg                 # crosses two pages, cropped 2:1; must start on an even page
- blank
```

`zoom: 1.1` on a spread or bleed crops in slightly so `focus` can move a face off the fold. `margin: 0.05` on a photos page makes that page's photos larger.

Page 1 is on the right. Also settable at the top: `title`, `subtitle`, `cover_photo`. Keep faces away from the middle of a spread.

## Print shops (checked 2026-12-22)

| Shop | Book | Takes a finished design? | Price and time |
|---|---|---|---|
| [Printique](https://www.printique.com/products/leather-photo-album/) (first choice) | 10×10" Premium flush-mount album on photographic paper, box included | Two-page spread templates, 6000×3000 px; cover made in its editor | 10×10" price and production time not found |
| [PrestoPhoto](https://www.prestophoto.com/help/12x12+Layflat+Photo+Book) | 12×12" seamless layflat, 4–100 pages | Yes: interior PDF plus front and back cover files | $74.99 at 20 pages on the heavier 450 paper, then $1.30 a page; $45.99 on 240 paper |
| [MILK](https://support.milkbooks.com/knowledge/uploading) | 11×11" Large Square album, thick board pages, 24–80 pages | Yes: JPEG spreads placed in its Design Studio; cover chosen there | Albums [from $221](https://www.milkbooks.com/); this size not confirmed. [14–21 days](https://www.milkbooks.com/shipping-information/) to make, 3–5 working days to ship |
| [Artifact Uprising](https://help.artifactuprising.com/hc/en-us/articles/360000290572-Custom-Layouts-101) | Layflat wedding album | Page images (PNG), not PDF | Not confirmed; no target built |
| [Dekora](https://www.dekoraalbum.com/product/fine-art-giclee-album/), [Red Tree](https://www.redtreealbums.com/) | Handmade albums | Sell to professional photographers | Would need a photographer to order |

Confirm with Printique how finished spreads are submitted for the Premium Album, and its page limits. Before ordering from MILK, confirm in the Design Studio that the Large Square *album* uses 564.8 × 285.4 mm spreads: its guide lists that size for "the Premium range (all formats)" without separating albums from books.
