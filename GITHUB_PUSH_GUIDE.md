# GitHub Push & GitHub Pages Guide

Copy the clean `repo/` folder to a standalone directory outside the local lab before initializing Git. Replace `<TARGET_DIR>` and `<YOUR_GITHUB_REPO_URL>` with your own values.

```sh
cp -r repo "<TARGET_DIR>"
cd "<TARGET_DIR>"
git init -b main
git add . && git commit -m "Initial release: CAD-Safety-Bench v1.0 & 6-tool offline CAD-Safety-MCP"
git remote add origin "<YOUR_GITHUB_REPO_URL>" && git push -u origin main
```

## Enable GitHub Pages (`docs/`)

1. Open your repository on GitHub and go to **Settings → Pages**.
2. Under **Build and deployment → Source**, choose **Deploy from a branch**.
3. Select branch **`main`** and folder **`/docs`**, then click **Save**.
4. Once built, your English page is served at `index.html` and the Chinese page at `index_zh.html` (both work offline with zero external CDN dependencies).
