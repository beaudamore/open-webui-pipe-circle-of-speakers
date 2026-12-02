# Custom stylesheet (`styles/custom.css`)

Open WebUI loads one extra stylesheet on every page, `/static/custom.css` (the `<link>` is in its
`app.html`). The file ships empty in the Open WebUI image. Replacing it with your own file, by a
Docker bind mount, is how the look of the site is changed without rebuilding Open WebUI.

## What is in this repo's file

[`styles/custom.css`](../styles/custom.css) is the stylesheet of the damore.ai Open WebUI instance.

| Part | What it does | Needed for the circle? |
| --- | --- | --- |
| Everything up to the last section | damore.ai theme: slate background, teal accents, sidebar, sign-in page, and hover styles for the terms / age modal. That modal is built by the site's `loader.js`, which is mounted separately and is not in this repo. | No. Site look only. |
| `CIRCLE OF SPEAKERS AVATARS` (last section) | Shows the speaker avatars the Function writes at 60px wide | Yes, on stock Open WebUI. See [speaker-avatars.md](speaker-avatars.md). |

For another site, keep that site's own stylesheet and add only the `CIRCLE OF SPEAKERS AVATARS`
section to the end of it.

## Mapping the file into the container (Docker Compose)

The file lives on the host and is mounted over the image's empty one, read-only.

1. Put the file on the host, in the stack's data folder. On this Mac:

   ```sh
   mkdir -p ~/docker-data/openwebui/frontend
   cp styles/custom.css ~/docker-data/openwebui/frontend/custom.css
   ```

2. In the compose file, add one line to the `volumes:` of the Open WebUI service:

   ```yaml
   services:
     open-webui:
       image: ghcr.io/open-webui/open-webui:0.13.5
       volumes:
         - /Users/beaudamore/docker-data/openwebui/data:/app/backend/data
         - /Users/beaudamore/docker-data/openwebui/frontend/custom.css:/app/backend/open_webui/static/custom.css:ro
   ```

   | Piece | Meaning |
   | --- | --- |
   | `/Users/beaudamore/docker-data/openwebui/frontend/custom.css` | The file on the host. Use an absolute path. On a Linux host this is that machine's path, for example `/sdb-disk/openwebui/damoreai/custom.css`. |
   | `/app/backend/open_webui/static/custom.css` | Where Open WebUI serves `/static/custom.css` from, inside the container. This is the path unless the stack sets the `STATIC_DIR` environment variable; then it is `<STATIC_DIR>/custom.css`. |
   | `:ro` | Read-only. **Required, do not remove it.** On every start Open WebUI deletes the files in its static folder and copies its own (empty) `custom.css` back (`backend/open_webui/config.py`, "Static DIR"). With `:ro` that copy fails and your file stays; without it the file on the host is emptied at each container start. |

   This is a bind mount of a single file, not a Docker named volume. The host file must exist
   before the stack starts; if it does not, Docker creates a folder with that name on the host
   instead. Delete that folder, put the file there and redeploy.

3. Redeploy the stack (in Portainer: update the stack). The mount is read when the container is
   created, so adding the line needs a redeploy. Changing the file later does not.

4. Check it:

   ```sh
   curl -s http://localhost:3000/static/custom.css | grep -c "CIRCLE OF SPEAKERS AVATARS"
   ```

   `1` means the container serves the file. Then reload the page in the browser; do a hard reload
   if the old look is still there, because the browser may have cached the stylesheet.

On this Mac the line is already in `openwebui-mac.yml` (`~/Source/compose-files`), and the mounted
file is `~/docker-data/openwebui/frontend/custom.css`.

## Changing the stylesheet

The file in this repo is the versioned copy; the file in `~/docker-data/openwebui/frontend/` is
the one the container serves. They are kept identical.

1. Edit `styles/custom.css` in this repo.
2. Copy it over the served file:

   ```sh
   cp styles/custom.css ~/docker-data/openwebui/frontend/custom.css
   ```

   `cp` onto the existing file rewrites it in place, which a single-file bind mount needs. Do not
   delete the served file and create a new one, and do not save it from an editor that replaces
   the file on save: the container can keep serving the old one until it is restarted.
3. Reload the page. No container restart.

To confirm the two copies match:

```sh
cmp styles/custom.css ~/docker-data/openwebui/frontend/custom.css && echo identical
```
