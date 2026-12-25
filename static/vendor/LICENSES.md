# Bundled third-party assets

The wall display works offline, so these assets ship with the app instead of
loading from a CDN.

| Asset | Version | Licence | Files |
|---|---|---|---|
| Inter, Outfit, DM Sans, Poppins, Montserrat, Raleway, Playfair Display, Lora (Google Fonts, latin + latin-ext subsets) | downloaded 2026-12-25 | SIL Open Font License 1.1 | `fonts/*.woff2`, `fonts/fonts.css`, full texts in `fonts/OFL.txt` |
| Font Awesome Free | 6.7.2 | Icons CC BY 4.0, fonts SIL OFL 1.1, code MIT | `fontawesome/css/all.min.css`, `fontawesome/webfonts/*.woff2`, `fontawesome/LICENSE.txt` |

To refresh: re-download the same families from fonts.googleapis.com (css2 API,
woff2) and `@fortawesome/fontawesome-free` from npm, then replace these files.
