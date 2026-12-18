# SSBM onboarding Word template — step-by-step

You only need Word (Desktop). Do these steps **once** on the master template, then editors never touch the `.dotx` again.

## What I already prepared for you

| Item | Location |
|------|----------|
| Master template | `D:\Documents\SSB Magazine\templates\SSBM_onboarding_master.dotx` |
| Practice copy | `D:\Documents\SSB Magazine\templates\SSBM_onboarding_working_copy.docx` |
| Page size | Letter (612 × 792 pt) — locked in the file |
| Margins (safe zone) | L/R **1.4″**, Top **1.5″**, Bottom **1.45″** |
| Style pack | `SSBM TOC`, `SSBM Body Telugu`, `SSBM English Meta`, … |

**Do not edit the original** `SSBM onboarding sample 1.docx` after the master exists — treat that as a backup sample.

---

## Part A — Open the master the right way (every month)

Editors must **never** double-click the `.dotx` and hit Save (that overwrites the master).

1. Open Word.
2. **File → New → Personal** (or **New from template**).
3. Choose **SSBM_onboarding_master**.
4. Word opens a **new untitled document** based on the template.
5. **File → Save As** → name it for the issue, e.g. `SSBM_2026_12_contents.docx`.
6. Work only in that new `.docx`.

If “Personal” templates are empty: copy `SSBM_onboarding_master.dotx` into  
`%APPDATA%\Microsoft\Templates\`  
then restart Word.

---

## Part B — Turn on the safe-zone guide (edit-only, never prints)

Word already has a print-safe guide. **Do not draw colored boxes** — those would show up in the merge PDF.

1. **File → Options → Advanced**.
2. Scroll to **Show document content**.
3. Tick **Show text boundaries**.
4. Click OK.

You will see a dotted box = the printable text area (your margins). This never appears in Print / Save as PDF / the merge pipeline.

Optional: **View → Gridlines** for alignment (also non-printing).

---

## Part C — Limit fonts to the SSBM style pack

1. Open the master `.dotx` **once** for setup:  
   Right-click `SSBM_onboarding_master.dotx` → **Open** (not double-click New).
2. **File → Options → Customize Ribbon** → tick **Developer** → OK.
3. **Review → Restrict Editing** (or Developer → Restrict Editing).
4. Under **Formatting restrictions**:
   - Tick **Limit formatting to a selection of styles**.
   - Click **Settings…**.
   - Click **None**, then tick **only** these:

     - `SSBM Masthead Telugu`
     - `SSBM TOC`
     - `SSBM TOC Header`
     - `SSBM Body Telugu`
     - `SSBM English Meta`
     - `SSBM English Title`
     - `SSBM Since Banner`
     - `SSBM Spacer`
     - (optional) `Normal` — leave unchecked if you want to force SSBM styles only

   - Untick **Allow AutoFormat to override…** if shown.
   - OK.

Leave the pane open — Part D continues in the same pane.

---

## Part D — Lock masthead + subscription; keep ~10 TOC lines editable

Your page-1 layout is **one big table**:

| Rows | Content | Goal |
|------|---------|------|
| 1–2 | SINCE 2002 + volume / month / issue | **Lock** (or unlock only the 3 issue cells if you change them monthly) |
| 3 | TOC column headers | **Lock** |
| 4 | TOC titles + page numbers (~10 lines) | **Keep editable** |
| 5–9 | Editors, convenors, subscription, UPI, email | **Lock** |
| Page 2+ | Article body | **Keep editable** |

### Recommended method: “No changes” + exceptions

1. Still in **Restrict Editing**.
2. Under **Editing restrictions**:
   - Tick **Allow only this type of editing in the document**.
   - Choose **No changes (Read only)**.
3. Select the **editable** regions (hold Ctrl to multi-select):
   - Click inside table **row 4** (the TOC entries) and select that whole row’s text, **or** select the cells that hold titles 1–10 and page numbers.
   - Go to **page 2** (and later body pages): press Ctrl+A on the body, or select from the first body paragraph to the end.
4. In the Restrict Editing pane → **Exceptions (optional)** → tick **Everyone**.
5. Click **Yes, Start Enforcing Protection**.
6. Set a password you will remember (store it in your NGO password notes).  
   Without a password, anyone can stop protection — use a password for the master.
7. **File → Save**, then close the `.dotx`.

### Monthly issue fields (volume / month / issue)

If editors must change **సంపుటి / month / సంచిక** each issue:

- Before enforcing protection, also select those three cells in row 2 and add them to **Everyone** exceptions, **or**
- Unlock the whole of row 2.

Leave rows 5–9 locked so subscription text is not accidentally edited.

---

## Part E — Quick monthly checklist for editors

1. **File → New** from `SSBM_onboarding_master` (never overwrite `.dotx`).
2. Save As `SSBM_YYYY_MM_….docx`.
3. Edit **only** the yellow/editable regions (TOC lines + body).
4. Use styles from the Home ribbon style gallery (`SSBM TOC`, `SSBM Body Telugu`, …) — font dropdown should stay limited.
5. Keep text inside the dotted text boundary.
6. **File → Save As → PDF** (or Print to PDF) → put the PDF in `print_merge/content/` and run the merge script as usual.
7. Guides / text boundaries do **not** go into the PDF.

---

## Part F — If something goes wrong

| Problem | Fix |
|---------|-----|
| Cannot type in TOC | Review → Restrict Editing → **Stop Protection** (password) → adjust exceptions → re-enforce |
| Wrong font appears | Apply an `SSBM …` style from the Styles pane; do not pick fonts from the font list |
| Text spills into Canva frame | Stay inside text boundaries; margins are already matched to the Letter merge |
| Accidentally saved over `.dotx` | Copy again from `SSBM onboarding sample 1.docx` by re-running `_prep_onboarding_template.py`, then redo Parts C–D |

---

## What you should do next (in order)

1. Confirm files exist under `D:\Documents\SSB Magazine\templates\`.
2. Do **Part B** (text boundaries) — 30 seconds.
3. Do **Parts C + D** on the `.dotx` once — ~10 minutes.
4. Test: New from template → edit TOC line 1 → confirm masthead/subscription cannot be edited → Save as PDF → check PDF has no guide lines.
5. Tell editors only the Part A + E checklist.
