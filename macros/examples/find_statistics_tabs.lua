-- OpenSAK Macro
-- Name: Find statistics in tabs
-- Author: OpenSAK
-- Version: 1.0
-- Requires-API: 6
-- Description: A starter for your own statistics page: tabs, your own CSS and a colour-scale heatmap
-- Permissions: open
--
-- Known limitations:
-- - This is a starter, not a finished report: it shows how to lay out and
--   style a page, with a few statistics in each tab. For many more
--   statistics see find_statistics.lua and owned_statistics.lua, and copy
--   what you need into the tabs here.
-- - The tabs need the stylesheet of opensak.html.page; printed, all tabs are
--   shown one below the other.
-- - Placed: the caches OpenSAK marks as yours from the account in Settings.
-- - The page is in English only.
--
-- Reads the finds and the caches you own in the active database (or in
-- DATABASE) and writes find_statistics_tabs.html into OpenSAK's temp folder
-- with three tabs: Finds, Placed and D/T. Then opens it in your browser.
--
-- Change the look in CSS below. The CSS variables and class names you can
-- override are listed in the description of opensak.html.page.

local DATABASE = nil          -- e.g. "My Finds"; nil = the active database
-- 2 colours (low → high) or 3 (low → middle → high) for the D/T grid
local DT_COLORS = { "#2e7d32", "#f9a825", "#c62828" }
local FILE = opensak.temp_dir() .. "/find_statistics_tabs.html"
local OPEN = true             -- open the page in the browser when done

-- Added after the built-in stylesheet, so these rules win.
local CSS = [[
/* Tables in the size of the chart text (12 px), with tighter rows */
table { font-size: 12px; }
th, td { padding: 2px 8px; }
/* Green charts: a different shade in the dark theme */
:root { --chart-color: #2e7d32; }
@media (prefers-color-scheme: dark) { :root { --chart-color: #66bb6a; } }
/* Bigger tabs */
.tabs > label { font-size: 16px; padding: 8px 18px; }
]]

local stats, chart, html = opensak.stats, opensak.chart, opensak.html
local name = DATABASE or opensak.database()
local STEPS = { 1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5 }

-- ── Finds ────────────────────────────────────────────────────────────────
local finds = {}
for c in opensak.caches{ found = true, database = DATABASE,
        fields = { "type", "difficulty", "terrain", "found_date" } } do
    if c.found_date then finds[#finds + 1] = c end
end

local finds_tab
if #finds == 0 then
    finds_tab = "<p>No found caches with a found date.</p>"
else
    local days = stats.summary(finds, "found_date")
    finds_tab = table.concat({
        html.tiles{
            { label = "finds", value = days.count },
            { label = "cache days", value = days.distinct },
            { label = "first find", value = days.min },
            { label = "last find", value = days.max },
        },
        "<h2>Finds per year</h2>",
        chart.bar(stats.group(finds, "found_date", { period = "year" }), { width = 900 }),
        "<h2>Finds per cache type</h2>",
        html.table(stats.group(finds, "type", { sort = "count" }),
                   { columns = { { "key", "Type" }, { "count", "Finds" } }, bars = { "count" } }),
    })
end

-- ── Placed ───────────────────────────────────────────────────────────────
local placed = opensak.sql([[
    SELECT gc_code AS code, name, cache_type AS type, date(hidden_date) AS hidden,
           difficulty, terrain
    FROM caches WHERE is_owner ORDER BY hidden_date]], nil, { database = DATABASE })

local placed_tab
if #placed == 0 then
    placed_tab = "<p>No caches marked as yours. Set your geocaching.com username in Settings.</p>"
else
    placed_tab = table.concat({
        html.tiles{ { label = "caches placed", value = #placed } },
        "<h2>Your caches</h2>",
        html.table(placed, { columns = { { "hidden", "Placed" }, { "code", "Code" },
                                         { "name", "Name" }, { "type", "Type" },
                                         { "difficulty", "D" }, { "terrain", "T" } } }),
    })
end

-- ── D/T ──────────────────────────────────────────────────────────────────
local dt = stats.pivot(finds, "difficulty", "terrain", { rows = STEPS, cols = STEPS })
local dt_tab = table.concat({
    "<p>" .. dt.filled .. " of 81 difficulty / terrain combinations found.</p>",
    chart.heatmap(dt, { row_title = "D", col_title = "T", colors = DT_COLORS, width = 560 }),
})

-- ── Page ─────────────────────────────────────────────────────────────────
local page = html.page{
    title = "Find statistics",
    subtitle = name,
    css = CSS,
    footer = "Written by OpenSAK " .. opensak.version() .. " on " .. os.date("%Y-%m-%d %H:%M"),
    html.tabs{
        { label = "Finds", body = finds_tab },
        { label = "Placed", body = placed_tab },
        { label = "D/T", body = dt_tab },
    },
}

local path = opensak.write_text(FILE, page)
print(#finds .. " finds, " .. #placed .. " placed → " .. path)
if OPEN then opensak.open(path) end
