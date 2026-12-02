# Speaker avatars

How the avatar next to each speaker's name is produced and sized. Applies to both
`pipe/circle_of_speakers.py` and `pipe/circle_of_speakers_v5.py`; the avatar code is the same.

## Where the picture comes from

For each speaker the Function writes one heading line into the reply:

```text
![<speaker name>](<avatar URL>) **<speaker name>**:
```

The avatar URL is built from two valves:

| Valve | Default | Meaning |
| --- | --- | --- |
| `PROFILE_THUMBNAIL_ROOT` | `/api/v1/models/model/profile/image?id={model_id}&width={size}` | URL template. `{model_id}` is the speaker's Open WebUI model id (URL-encoded), `{size}` is `PROFILE_IMAGE_SIZE`. Empty = no picture, name only. |
| `PROFILE_IMAGE_SIZE` | `60` | Width in pixels, filled into `{size}`. |

The default is Open WebUI's own model image endpoint: the picture set on the speaker model in
Admin Panel → Models. Nothing else has to run.

A value without placeholders is read as a prefix and becomes `<root><model id>?width=<size>`. That
form was for an external image-resizing container, which is no longer used.

The heading line is also read back by the Function (to split a stored circle reply into speakers,
see [prompt-layout.md](prompt-layout.md)) and by the Play Circle Audio action (the model id in the
URL picks the voice). Keep the URL form when changing how the picture is sized.

## Why the picture was full size

Stock Open WebUI's `/api/v1/models/model/profile/image` takes only `id`. It ignores `width` and
returns the stored picture at its stored size (checked on 0.13.5, `routers/models.py`). The chat
then shows it as wide as the picture is, up to the width of the chat column.

Resizing on the server is a separate change to Open WebUI: branch
`feature/model-profile-image-width` in `~/Source/open-webui-profile-image-width` (open-webui
discussion #32756). It is not part of the stock image.

## How it is sized now: a CSS rule

The size is set in the browser by one rule in the Open WebUI custom stylesheet.

- **File in this repo:** [`styles/custom.css`](../styles/custom.css). How it is mounted into the
  container and how to change it: [custom-css.md](custom-css.md).
- **File the container serves on this Mac:** `~/docker-data/openwebui/frontend/custom.css`, a copy
  of the repo file, bind-mounted read-only as `/app/backend/open_webui/static/custom.css`. Open
  WebUI loads it on every page as `/static/custom.css`.
- **Section:** `CIRCLE OF SPEAKERS AVATARS`, at the end of the file.

```css
img[data-cy="image"][src*="/models/model/profile/image"][src*="width="] {
  width: 60px !important;
  max-width: 60px !important;
  height: auto !important;
}
```

What each part of the selector does:

| Part | Purpose |
| --- | --- |
| `img[data-cy="image"]` | Only images drawn by Open WebUI's image component, which chat messages use. The click-to-enlarge preview has no such attribute, so the enlarged picture stays full size. |
| `[src*="/models/model/profile/image"]` | Only Open WebUI's model image endpoint. Other pictures in a reply are untouched. |
| `[src*="width="]` | Only the URLs the Function writes. Open WebUI's own avatars (model picker, message header) call the same endpoint without `width=` and are untouched. |

### What to know

- **The size is fixed in the CSS.** `PROFILE_IMAGE_SIZE` does not change the displayed size while
  the server ignores `width`. To change it, change the two `60px` values in the rule.
- **The full-size picture is still downloaded**; only the display is small.
- **A page reload applies a change**; if the old size still shows, do a hard reload, because the
  browser may have cached the stylesheet. No container restart: the file is read from the mount on
  each request. Edit the file in place (append or change lines); do not replace it with a new file, or
  the container may keep serving the old one until it is restarted.
- **Every circle is covered**, 4.0 and 5.0, as long as `PROFILE_THUMBNAIL_ROOT` is the default.
- **A circle whose `PROFILE_THUMBNAIL_ROOT` points elsewhere** (the old external resizer prefix) is
  not matched by the rule.
- **Another Open WebUI instance** needs the same rule in its own custom stylesheet.

### When to remove the rule

When the running Open WebUI resizes on the server (the `width` feature above is in the image you
run), delete the `CIRCLE OF SPEAKERS AVATARS` section. `PROFILE_IMAGE_SIZE` then controls the size
again and the browser downloads the small picture.
