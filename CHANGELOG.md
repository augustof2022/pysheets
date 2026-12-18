# Changelog

## Unreleased
- **Send to another file:** the new **Send** button on the toolbar copies this tab, the tabs you choose or every tab into a file on your computer, without opening it. Turn on **Only filtered rows** to send just what the filters show. A PySheets or Excel workbook gets them as new tabs (or replaces the tab with the same name); its other tabs are kept, so when you open it the data is there. A CSV, TSV, Parquet or JSON file gets the rows added at the end, with columns matched by header, or its contents replaced. Choose an existing file or create a new one; recent destinations are a click away. Also on the tab menu, and in the status bar when a filter is on.
- **Pull from a file:** the new **Pull** button brings data in from any file PySheets can open (PySheets, Excel, CSV, TSV, Parquet, JSON, SQLite, DuckDB). Pick the tab, or several to stack them, tick the columns you want, add conditions per column (is, is any of, contains, greater than, between, empty…) and watch the preview. The rows go into a new tab or an existing one. The tab stays linked: **Refresh** pulls again with the same settings, PySheets offers it when the file changes, and columns you add next to the data are kept. Right-click the tab → **Edit pull…** to change the columns or conditions.
- The toolbar's text buttons fold to icons when the window is narrow, so Export stays in view.

## 0.5.11
- **Convert formulas to values:** select a column (or any cells), right-click and choose **Convert formulas to values**. The cells keep what they show and the formulas are removed, like copying and pasting as values in Google Sheets, so the sheet no longer recalculates them. A FILTER result is kept whole; a column formula keeps working in rows outside the selection. On a filtered view only the visible rows are converted. One Undo brings the formulas back. Also in the Edit menu and on row headers.
- **The grid no longer goes black while you write a formula:** editing a formula in a far-right cell (say X2) and clicking a far-left cell (say A2) to pick it pushed the whole grid out of view, leaving a black area until the formula was finished. The grid now stays in place.
- **FILTER as a lookup is much faster:** `=FILTER(Other!B:B, Other!A:A=A2)` (or `INDEX(FILTER(…), 1)`) filled down a column compared every row with every row of the other tab. On 5,000 × 2,500 rows it took about 10 seconds, and every later sort, undo or edit waited again. It now takes a fraction of a second, with the same matches (including ones that differ only by spaces, case or leading zeros).

## 0.5.10
- **Save As works again:** saving from the desktop app stopped with "CSV (comma-separated) (*.csv) is not a valid file filter" and no save dialog appeared. The dialog now opens and every format (PySheets, Excel, CSV, TSV, Parquet, JSON) can be chosen.

## 0.5.9
- **Paste fills the selected range, also on a filtered view:** copy a cell, select a range and paste, and every cell in the range gets the value, not just the first one. With a filter on, only the rows the filter shows get it; hidden rows stay as they were. A copied block of several cells is repeated when the selection is a whole number of copies of it (2 rows into 6 selected rows pastes it 3 times), as in Excel; otherwise it's pasted once at the top left of the selection. Formulas shift to each copy, and one Undo reverses the whole paste. Cut and paste still moves the cells once.

## 0.5.8
- **Query tabs (combine, pick columns, filter):** Data → Query tabs… opens a side panel that works like a `SELECT … WHERE …` query, without writing one. Tick one or more tabs and their rows are stacked into one list, with columns that have the same header lined up (case and spaces don't matter). Tick the columns to return and drag them into order; **Source tab** adds the name of the tab each row came from. Add conditions to keep only the rows you want: *is*, *is not*, *is any of* / *is none of* (tick values from a list with counts), *contains*, *starts with*, *greater than*, *between*, *is after* (dates typed as 1/31/2026 work), *is empty*… and match all or any of them. Sort and remove duplicate rows if you like. A live preview shows the first rows and how many match.
- **The result is a normal tab you can edit:** put it in a new tab, or in an existing tab (replace its data, or add the rows below it with columns matched by header). It holds plain values, so you can change cells and add columns and formulas. The tab keeps its query (a filter icon on the tab): Data → **Edit query…** reopens the settings and **Update tab** runs them again, asking first if you edited the tab since. Undo reverses every run.

## 0.5.7
- **Windows animations are back:** minimizing slides the window down into the taskbar, maximize and restore down animate between sizes, closing fades the window out, and clicking the taskbar button brings it back with the same animation. Windows draws these with its own easing. The header is still the only title bar. Maximize now uses Windows' own maximize, so Win+Up / Win+Down and the taskbar also work, and the maximize / restore icon follows them.

## 0.5.6
- **One title bar:** on Windows the PySheets header is now the window's title bar. The extra Windows title bar above it is gone, and minimize, maximize and close sit at the top right next to the light/dark theme button. Drag the header (any empty part, or the logo) to move the window, double-click it to maximize or restore, and drag any edge or corner to resize. Maximize leaves the taskbar visible, and Close still asks about unsaved changes. Other systems keep their usual title bar.
- **Filtered rows to a new tab or a file in one click:** while a filter is on, the bottom bar shows **Copy to new tab** and **Export** next to the row count. Copy to new tab puts the header and the rows the filter shows into a new tab right after this one (values, with the same column formats and widths), so there's no need for a FILTER formula and a pasted header. Export opens the Export dialog with **Only filtered rows** already on, for CSV, Excel, Parquet and the other formats. Both are also in the **Data** menu.

## 0.5.5
- **Updating from 0.5.3 works:** the 0.5.4 download was the 0.5.3 build by mistake, so updating left you on 0.5.3. This release also brings the 0.5.4 changes: **Sign in with Google** works out of the box, and the privacy policy and terms are included. PySheets no longer offers an update whose installer is not newer than the version you have, and a release can't be published unless its tag matches the app version.
- **Filter by values works on every row:** the value list in a filter shows the first 1,000 values, but your choices now apply to the whole column. Unticking (Blanks) on 100,000 rows with 30,000 blanks shows the other 70,000, not just the 1,000 listed. Typing a search ticks every match, and OK shows every row whose value contains it (for example, all 80,000 "open" rows, not the first 1,000). Untick single values to leave them out. Reopening the filter shows the search again.
- **Shift+click ranges in formulas:** while typing a formula (FILTER, SUM, …), click a column header or cell, then Shift+click another to turn the reference into a range (`A:A` → `A:C`, `B2` → `B2:D6`). Shift+click used to replace the first reference with the new column.
- **Export chosen tabs:** the Export dialog has **Choose tabs** next to This tab / All tabs. Pick any set of tabs and they go into one Excel / SQLite / DuckDB file (or one file per tab for CSV, TSV, Parquet, JSON).
- **Excel and CSV files stay Excel and CSV:** File → Open on an .xlsx, .csv, .tsv, .parquet or .json file opens it as the workbook, and File → Save writes back to that file in the same format (the first Save asks once whether to keep the format, since formulas are written as values). A double-clicked file does the same. Save As lets you choose PySheets, Excel, CSV, TSV, Parquet or JSON. Files PySheets can't write (.xls, .xlsm) are saved as a copy through Save As. The title shows the file type (e.g. `XLSX`). To add a file's data to the open workbook instead, choose **Add as new tabs** in the open dialog.

## 0.5.4
- **Sign in with Google works out of the box:** the Google dialog shows a single **Sign in with Google** button. Pick your own account and allow read-only access. You no longer need a credentials.json from someone else first. You can still use your own credentials.json, an existing script folder or a service-account key under "Other ways to sign in".
- **Privacy policy and terms:** see [PRIVACY.md](PRIVACY.md) and [TERMS.md](TERMS.md). PySheets only reads your sheets, keeps your login on your computer and sends nothing to anyone else.

## 0.5.3
- **Much faster INDEX/MATCH:** `INDEX(…, MATCH(…, 0))` as a column formula now runs as one keyed lookup, the same speed as VLOOKUP/XLOOKUP. Over 303,981 rows it went from 57 s to 0.13 s. Pasting, typing, clearing or deleting cells that such a formula looks at used to wait for that re-run (several seconds); it now takes a fraction of a second.
- **Faster lookups with row-bounded ranges:** VLOOKUP / XLOOKUP / INDEX-MATCH over ranges like `Other!A2:A5000` in a column formula went from about 3 s (5 s after each edit) to under 0.3 s.
- **Shifting ranges warning:** when a lookup formula is filled down a column and its ranges would move down one row per row (`A2:A5000` → `A3:A5001` …, so lower rows stop finding keys near the top), PySheets says so and offers **Fix ranges** (`A$2:A$5000`).
- **MATCH with match type 1 / -1** ignores empty cells, as in Google Sheets (blank rows below the data used to count as 0), and INDEX/MATCH on a text column returns the header when the key is the header text.

## 0.5.2
- **Formulas across tabs:** while typing a formula you can click other tabs and keep typing. The keyboard stays in the formula across as many tabs as you like, and clicking a tab no longer takes it away. The formula help card no longer blocks clicks on the grid: it fades when you point at it, and F1 shows or hides it.
- **Formulas across files:** File → Use another file in formulas… adds the tabs of another .pysheets workbook, Excel, CSV or Parquet file to this workbook as linked tabs, so INDEX/MATCH, FILTER, VLOOKUP… can use data from both. Opening a second .pysheets file offers the same. When that file changes, PySheets offers Refresh; columns you add yourself are kept.
- **Find:** Ctrl+F (or Ctrl+H) always jumps into the search box with the text selected, even when the find bar is already open.

## 0.5.1
- **Find:** the search starts when you press Enter, the box says "Press Enter" while you type and shows a spinner with "Searching…" while it runs. Jumping to the next match no longer rescans the whole sheet (the match count is reused until the data changes), and the search for it starts near the current cell. An invalid regular expression now shows a message instead of nothing.
- **Formulas:** while editing a formula, clicking a column header inserts a whole-column reference (`Sheet1!M:M`) and a row header a whole-row reference; drag across headers for several. This used to end the formula and jump back to the tab being edited.
- **Window title:** the taskbar shows the workbook's file name (`Budget — PySheets`, with `•` when there are unsaved changes), so several open PySheets windows can be told apart.

## 0.5.0
- **Filtered views edit only what you see:** with a filter on, clearing, deleting rows, pasting (each line goes to the next visible row), copying, fill down / drag-fill, Ctrl+Enter column fills, formatting and text cleanup affect only the visible rows. Hidden rows are never changed, and the toast says how many visible rows were affected.
- **Format-tolerant lookups:** VLOOKUP, XLOOKUP, MATCH, HLOOKUP, the COUNTIF/SUMIF family and FILTER match keys that differ only in format (123 vs "00123", trailing or non-breaking spaces, "1,234" vs 1234, invisible characters). Exact matches win; format-only matches get an amber corner and a summary after the formula runs (exact / format differs / really missing).
- **Data → Check key matches:** compares two key columns, explains each mismatch, lists keys that are really missing, and normalises both columns to numbers or text (optionally keeping a copy of the originals). Switch lookups between Smart and Strict matching.
- New function `CLEANKEY(value)`.
- Large exception lists in column formulas no longer slow evaluation down.

## 0.4.0
- **Documentation inside the app:** Help → Documentation (F1) covers getting started, importing, the grid, formulas, every function, data tools, formatting, Google Sheets, Python scripts, exporting and shortcuts, with search. "Learn more" in the formula help card opens that function's page.
- **Check for updates:** Help → Check for updates… shows your version, tells you when you're on the latest release, and installs a new version with one click (verified download, PySheets reopens by itself).

## 0.3.4
- Workbooks are saved in Documents\PySheets and exports in Documents\PySheets\Exports. File → Open PySheets folder.

## 0.3.3
- Tooltips with names, shortcuts and descriptions on every toolbar button.
- Google Sheets-style formula help card: syntax, example, summary and every argument explained.
- Fixed the text cursor appearing before the last typed character in cells.

## 0.3.2
- Google Sheets requires signing in first; refreshes resume after signing in.

## 0.3.0
- Borders and merged cells.
- Google Sheets: linked sheets with Refresh, and consolidating a tab from a list of spreadsheets.
- Python scripts (macros, custom formula functions, running existing .py files).
