# Third-party software / Fremdsoftware

RipNamer itself is MIT-licensed (see `LICENSE`). The Windows package (`RipNamer-vX.Y-windows.zip`) also
contains the following independent programs in the `tools` folder. They are **not** part of RipNamer's code:
RipNamer only starts them as separate programs. Each keeps its own license, printed in the `licenses` folder;
the exact versions are listed in `licenses/VERSIONS.txt`.

RipNamer selbst steht unter der MIT-Lizenz (siehe `LICENSE`). Das Windows-Paket enthält zusätzlich im Ordner
`tools` die folgenden eigenständigen Programme. Sie sind **nicht** Teil des RipNamer-Codes – RipNamer startet
sie nur als eigene Programme. Jedes behält seine eigene Lizenz (Texte im Ordner `licenses`, genaue Versionen in
`licenses/VERSIONS.txt`).

| Program | License | Copyright | Source code |
|---|---|---|---|
| **FFmpeg** (`tools/ffmpeg/ffmpeg.exe`) – LGPL build by BtbN | GNU LGPL 2.1 or later | the FFmpeg developers | <https://ffmpeg.org/download.html> · build scripts: <https://github.com/BtbN/FFmpeg-Builds> |
| **MKVToolNix** (`tools/mkvtoolnix/mkvmerge.exe`, `mkvextract.exe`) | GNU GPL 2.0 | Moritz Bunkus and contributors | <https://mkvtoolnix.download/source.html> |
| **Tesseract OCR** (`tools/tesseract/`) – Windows build by UB Mannheim | Apache License 2.0 | Google, Inc. and the Tesseract contributors | <https://github.com/tesseract-ocr/tesseract> · build: <https://github.com/UB-Mannheim/tesseract> |
| **Tesseract language data** (`eng`, `deu`, `osd`) | Apache License 2.0 | Google, Inc. | <https://github.com/tesseract-ocr/tessdata> |

**Source code (GPL/LGPL):** For every release, the complete source code of the bundled FFmpeg and MKVToolNix
versions is published next to the Windows package as `RipNamer-vX.Y-third-party-sources.zip` on the same
GitHub release page.

**Quelltext (GPL/LGPL):** Zu jedem Release liegt der vollständige Quelltext der mitgelieferten FFmpeg- und
MKVToolNix-Versionen als `RipNamer-vX.Y-third-party-sources.zip` auf derselben GitHub-Release-Seite.

The window of RipNamer.exe uses **Microsoft Edge WebView2**, which is part of Windows 10/11 and is *not* bundled.
Python and the Python packages inside `RipNamer.exe` (requests, Pillow, pywebview, pythonnet) are under the
PSF, Apache-2.0, HPND/MIT-CMU, BSD-3-Clause and MIT licenses.

Das Fenster von RipNamer.exe nutzt **Microsoft Edge WebView2**, das in Windows 10/11 enthalten ist und *nicht*
mitgeliefert wird.

These programs are distributed WITHOUT ANY WARRANTY. Diese Programme werden OHNE JEDE GEWÄHRLEISTUNG weitergegeben.
