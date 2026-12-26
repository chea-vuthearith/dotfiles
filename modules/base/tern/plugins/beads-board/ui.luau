--!strict
-- Draws `actions.model` of ./actions.luau in the popup, and sends what the user does to ./window.luau. It holds no state
-- but the parts of the model that are not sent again, and what still moves. How it moves is in ./board.css.
local kit = tern.kit
local el = kit.el
local view = kit.view()

local GLIDE = { flip = 280, bounce = 0, exit = 160 } -- the motion of Tern's own tabs
local LEAVE = { mode = 120, help = 120, sheet = 140 } -- ms, --leave-pop and --leave-modal, which only a sheet can read
local BUSY = "⠋\n⠙\n⠹\n⠸\n⠼\n⠴\n⠦\n⠧\n⠇\n⠏" -- Tern's own spinner
local LINE = 40 -- px that j scrolls
local PASS = 60 -- new cards in one pass: Tern gives up one that takes longer than 50 ms
local HOLDER = "app/keys"

-- chord -> what ./actions.luau and ./board.luau call the key
local CHORDS: { [string]: string } = { ["alt+w"] = "alt+w" }
for key in string.gmatch("duoi", ".") do
	CHORDS["ctrl+" .. key] = "ctrl+" .. key
	CHORDS["cmd+" .. key] = "ctrl+" .. key -- what a window on Linux calls Ctrl
end
for key in string.gmatch("abcdefghijklmnopqrstuvwxyz", ".") do
	CHORDS[key] = key
end
for key in string.gmatch("agjkpy", ".") do
	CHORDS["shift+" .. key] = string.upper(key)
end
for key in string.gmatch("{}[]/.?!+-", ".") do
	CHORDS[key] = key
end
for _, key in { "down", "up", "right", "left", "enter", "space" } do
	CHORDS[key] = key
end

-- What the list beside a program takes. Every other key stays with Tern.
local BESIDE: { [string]: string } = {}
for chord, key in CHORDS do
	if string.find(" j k g G { } [ ] r . l up down right enter ctrl+d ctrl+u ctrl+o ctrl+i ", ` {key} `, 1, true) then
		BESIDE[chord] = key
	end
end

local MARK = { closed = "✓", in_progress = "●" }

local rows: { [string]: any } = {}
local cols: { any } = {}
local card: any = nil
local live: any = nil
local drawn = 0 -- counts the cards and lives that arrived, for `memo`
local card_at, live_at = 0, 0
local version = 0
local framed = 0 -- version of the last frame that was read
local frames: { any } = {} -- to do once all cards are drawn
local ready: { [string]: boolean } = {} -- the cards that were drawn before
local fresh = 0 -- cards the running pass drew for the first time
local again = false -- the next pass is on its way
local shown: any = nil -- the last model
local going: { [string]: any } = {} -- what the last model lacks and still fades, by its name in the model
local glides = 0 -- how often the cards were set to glide
local gliding: { string } = {} -- nodes that glide when they get another place
local sheets = 0 -- how many were opened
local warned = 0 -- lines above the list
local holder = HOLDER -- what gets the focus back after a click
local focus = 0 -- grows in the model when something else had the focus
local keys: { card: string?, live: string?, moves: string?, cards: { [string]: string } } = { cards = {} } -- of nodes
local tops: { [string]: { top: number, page: number, last: number } } = {} -- of what scrolls

-- Every event tells which model was drawn last, so that the next one can leave out what is here.
local function tell(ui: any, what: string, value: string, about: string?)
	ui.send(version .. " " .. (about or ""), what, value)
end

local function send(what: string, value: string): (ui: any) -> ()
	return function(ui)
		tell(ui, what, value)
		ui.focus(holder)
	end
end

local function press(key: string): { [string]: any }?
	return if key ~= "" then { click = send("press", key) } else nil
end

local function txt(parent: any, key: any, class: string, text: string): any
	return el(parent, key, "span", { class = class, text = text })
end

local function box(parent: any, key: any, class: string, props: any?): any
	local p = props or {}
	p.class = class
	return el(parent, key, "div", p)
end

local function markdown(parent: any, key: any, token: string)
	el(parent, key, "div", { class = "text", embed = { kind = "native", value = token } })
end

-- `pieces` of ./board.luau: the name of another card goes to it.
local function names(parent: any, pieces: { any })
	for i, piece in pieces do
		if piece.id then
			local on = { click = send("jump", piece.id) }
			el(parent, "to" .. i, "span", { class = "link", text = piece.text, ["aria-label"] = piece.text, on = on })
		else
			txt(parent, i, "", piece.text)
		end
	end
end

local function worker(parent: any, key: any, agent: any)
	local node = txt(parent, key, "card-agent" .. (if agent.active then " live" else ""), "")
	if agent.active then
		local busy = el(node, "busy", "span", { class = "busy", ["aria-hidden"] = "true" })
		txt(busy, "strip", "busy-strip", BUSY)
	else
		txt(node, "rests", "", "○ ")
	end
	txt(node, "name", "", agent.name)
end

local function scrolled(_, ev: any)
	tops[ev.key] = { top = ev.scrollTop, page = ev.clientHeight, last = ev.scrollHeight - ev.clientHeight }
end

-- Tern lets go of the end by itself only when the wheel scrolls, not when `ui.scroll` does.
local function log_scrolled(ui: any, ev: any)
	scrolled(ui, ev)
	if ev.scrollTop >= tops[ev.key].last - 1 then
		ui.follow(ev.key, true)
	end
end

local function bar(app: any, m: any)
	local node = box(app, "bar", "bar")
	local tabs = box(node, "tabs", "tabs")
	local function tab(key: number, name: string, value: string, on: boolean)
		local class = "tab" .. (if on then " on" else "")
		el(tabs, key, "button", { class = class, text = name, tabindex = "-1", on = { click = send("repo", value) } })
	end
	tab(0, "All projects", "", m.repo == nil)
	for i, repo in m.repos do
		tab(i, repo, repo, m.repo == repo)
	end
	local status = box(node, "status", "status")
	if m.old then
		txt(status, "old", "old wait", "Cards from before, reading the new ones")
	end
	if m.workers then
		local workers = box(status, "workers", "workers", { ["aria-label"] = m.workers })
		txt(workers, "text", if m.starved then "wait" else "", m.workers)
		for _, key in { "-", "+" } do
			el(workers, key, "button", { class = "tab", text = key, tabindex = "-1", on = press(key) })
		end
	end
	if m.loaded then
		local class = if m.need > 0 then "need redtext" else "need dim"
		txt(status, "need", class, if m.need == 1 then "1 needs you" else m.need .. " need you")
	end
end

-- The rows of a menu: the key, what it does, and maybe why.
local function menu_rows(parent: any, rows: { { string } })
	for i, row in rows do
		local class = "menu-row" .. (if row[1] ~= "" then " can" else "")
		local line = box(parent, i, class, { ["aria-label"] = row[2], on = press(row[1]) })
		txt(line, "key", "menu-key", row[1])
		txt(line, "does", if row[3] then "strong" else "", row[2])
		if row[3] then
			txt(line, "why", "dim", row[3])
		end
	end
end

local function fading(part: any): string
	return if part then "" else " leaving"
end

local function list(body: any, m: any)
	keys.moves = nil
	local node = box(body, "cols", "cols", { on = { scroll = scrolled } })
	for _, column in cols do
		local sec = box(node, column.id, "sec" .. (if column.n == 0 then " empty" else ""), {
			on = {
				drop = function(ui: any, ev: any)
					tell(ui, "drop", string.match(ev.value, "^[^\t]*") :: string, column.id)
				end,
			},
		})
		local head = box(sec, "head", "sec-head")
		txt(head, "name", "strong", column.name)
		txt(head, "n", "dim", column.n .. (if column.hidden then "  hidden" else ""))
		local cards = box(sec, "rows", "rows")
		for _, id in column.ids do
			local row = rows[id]
			if not ready[id] then
				if fresh == PASS then
					return
				end
				fresh += 1
				ready[id] = true
			end
			local class = "card "
				.. row.tone
				.. (if id == m.sel then " sel" else "")
				.. (if m.marks and m.marks[id] then " here" else "")
			local on = {
				click = function(ui: any, ev: any)
					if not string.find(ev.target or "", "/to%d+$") then -- not on the name of another card
						send("pick", id)(ui)
					end
				end,
			}
			-- keyed in the list and not in the column, so that it stays the same node in another one
			local item = kit.place(node, id, cards, "div", {
				class = class,
				["aria-label"] = row.title,
				on = on,
				drag = if m.beside then nil else { payload = id, axis = "both" },
			})
			keys.cards[id] = item.key
			if not kit.memo(item, row.version) then
				local main = box(item, "main", "card-main")
				txt(main, "title", "card-title", row.title)
				local meta = box(main, "meta", "meta")
				for i, tag in row.tags do
					if tag.pieces then
						names(txt(meta, i, "tag " .. tag.class, ""), tag.pieces)
					else
						txt(meta, i, "tag " .. tag.class, tag.text)
					end
				end
				if row.agent then
					worker(item, "agent", row.agent)
				end
			end
			local mode = m.mode or going.mode
			if mode and mode.under == id then
				local moves = box(cards, "moves", "moves" .. fading(m.mode), { ["aria-label"] = mode.title })
				keys.moves = moves.key
				menu_rows(moves, mode.rows)
			end
		end
	end
end

-- What its worker or its planner does, under the open card.
local function live_box(panel: any)
	local node = box(panel, "live", "live-box")
	local head = live.head
	local plans = head.worker == "planner" -- as ../../../dispatcher/follow.py names it
	local active = if plans then head.state == "working" else card.agent ~= nil and card.agent.active
	if kit.memo(node, `{live_at} {active}`) then
		return
	end
	worker(box(node, "head", "live-head"), "who", { name = if plans then "Planner" else head.worker, active = active })
	local log = box(node, "log", "live-log", { follow = true, on = { scroll = log_scrolled } })
	keys.live = log.key
	for _, line in live.lines do
		if line.who == "tool" then
			box(log, line.n, "live-tool", { text = line.text })
		elseif line.who == "you" then
			local said = box(log, line.n, "live-you")
			txt(said, "you", "accent", "you")
			txt(said, "text", "live-said", line.text)
		else
			markdown(log, line.n, "line " .. line.n)
		end
	end
	if live.lost then
		box(node, "lost", "wait", { text = "Not connected, trying again. " .. live.lost })
	end
	for i, text in head.waiting do
		local said = box(node, "w" .. i, "live-you")
		txt(said, "you", "accent", "you")
		txt(said, "text", "live-said", text)
		txt(said, "waits", "wait", "waits for the worker to wake")
	end
	if plans then
		local go = box(node, "go", "live-write", { on = { click = send("planner", "") } })
		txt(go, "text", "", "Go to the planner")
		txt(go, "key", "menu-key", "Enter")
	end
end

local function card_parts(parts: any, at: number?)
	box(parts, "title", "panel-title", { text = card.title })
	box(parts, "sub", "dim sub", { text = card.sub, ["aria-label"] = card.sub })
	if card.agent or card.planner or card.red or card.wait then
		local why = box(parts, "why", "why")
		if card.agent then
			worker(why, "agent", card.agent)
		end
		if card.planner then
			worker(why, "planner", card.planner)
		end
		if card.red then
			names(box(why, "red", "redtext"), card.red)
		end
		if card.wait then
			names(box(why, "wait", "wait"), card.wait)
		end
		if card.also then
			names(box(why, "also", "dim"), card.also)
		end
	end
	if card.review then
		txt(box(parts, "review", "meta"), "tag", "tag", card.review)
	end
	if card.desc then
		markdown(parts, "desc", "desc " .. card.id)
	else
		box(parts, "none", "dim", { text = "No description" })
	end
	for i, item in card.items do
		local on = { click = send("item", tostring(i)) }
		local class = "item" .. (if i == at then " on" else "") .. (if item.skip then " skip" else "")
		local node = box(parts, "it" .. i, class, { on = on })
		local says = box(node, "says", "item-says")
		txt(says, "from", "dim", item.from)
		txt(says, "text", "", item.says)
		if item.verdict then
			box(node, "verdict", "dim", { text = item.verdict })
		end
		if item.skip or item.answer ~= "" then
			local answer = if item.skip then "Skipped" else item.answer
			box(node, "answer", "item-answer", { text = answer, ["aria-label"] = answer })
		end
	end
	if #card.tasks > 0 then
		local tasks = box(parts, "tasks", "tasks")
		for i, task in card.tasks do
			local node = box(tasks, i, "task " .. task.state)
			txt(node, "mark", "mark", MARK[task.state] or "○")
			txt(node, "title", "", task.title)
		end
	end
	if #card.comments > 0 then
		local comments = box(parts, "comments", "comments")
		for i, comment in card.comments do
			local node = box(comments, i, "comment")
			local head = box(node, "head", "comment-head")
			txt(head, "who", "strong", comment.who)
			txt(head, "when", "dim", comment.when)
			markdown(node, "text", i .. " " .. card.id)
		end
	end
end

-- ── fields ─────────────────────────────────────────────────────────────────

-- The field with the last change: the box that is as high as its text, and that text.
local typed: { size: string?, text: string } = { text = "" }

-- A field for a text of more than one line in `grow`, which `cx:prompt` can't do. It is as high as its text. `name` is
-- the start of its classes.
local function text_field(grow: any, name: string, label: string, hint: string, text: string, on: any)
	local size = grow.key .. "/size"
	local now = if typed.size == size then typed.text else text
	-- in the same place as the field, and it makes both as high as the text; the space shows an empty last line
	box(grow, "size", name .. "-size", { text = now .. " ", ["aria-hidden"] = "true" })
	local changed = on.input
	on.input = function(ui: any, ev: any)
		typed = { size = size, text = ev.value }
		ui.text(size, ev.value .. " ")
		changed(ui, ev.value)
	end
	local props = { class = name .. "-field", value = text, placeholder = hint, ["aria-label"] = label, on = on }
	props.tabindex = "-1"
	kit.field(grow, "text", props, true)
end

local WRITE = "app/body/panel/write"

-- Another text from the board, or another card, is another field.
local function write_node(write: any): string
	return `of {write.gen} {write.id}`
end

local function write_field(write: any): string
	return `{WRITE}/line/{write_node(write)}/text`
end

-- The field for a comment, which the worker of the card reads too.
local function write_box(panel: any, m: any)
	local write = m.write
	local field = write_field(write)
	local node = box(panel, "write", "write" .. (if m.writing then " on" else ""), {
		on = {
			click = function(ui: any)
				ui.focus(field)
			end,
		},
	})
	local line = box(node, "line", "write-line")
	text_field(box(line, write_node(write), "write-grow"), "write", write.hint, write.hint, write.text, {
		input = function(ui: any, text: string)
			tell(ui, "comment", text, `{write.gen} {write.id}`)
		end,
		focus = function(ui: any)
			if holder ~= field then
				tell(ui, "write", "")
			end
		end,
		-- seen as it goes down; the line it adds to this field is not read any more
		keydown = function(ui: any, ev: any)
			if ev.value == "Tab" then
				tell(ui, "press", "tab")
			elseif ev.value == "Enter" and not (ev.shift or ev.alt) then
				tell(ui, "press", "enter")
			end
		end,
	})
	if not m.writing then
		txt(line, "key", "menu-key", "Space c")
	end
	if write.says then
		local class = "write-says " .. (if write.bad then "redtext" else "dim")
		box(node, "says", class, { text = write.says, role = "status", ["aria-label"] = write.says })
	end
end

local function panel(body: any, m: any)
	local working = live ~= nil and live.id == card.id and live.head ~= nil and live.head.worker ~= nil
	local node = box(
		body,
		"panel",
		"panel" .. (if working then " with-live" else ""),
		{ role = "region", ["aria-label"] = card.title }
	)
	-- keyed by the card: another card starts at its top
	local parts = box(node, "of " .. card.id, "parts", { on = { scroll = scrolled } })
	keys.card = parts.key
	local at = if m.inside then m.item else nil
	if not kit.memo(parts, `{card_at} {at}`) then
		card_parts(parts, at)
	end
	if working then
		live_box(node)
	end
	if m.write then
		write_box(node, m)
	end
end

local function mode_box(app: any, mode: any, class: string)
	local node = box(app, "mode", "menu" .. class, { role = "dialog", ["aria-label"] = mode.title })
	box(node, "title", "strong title", { text = mode.title })
	if mode.rows then
		menu_rows(box(node, "rows", "menu-rows" .. (if mode.wide then " wide" else "")), mode.rows)
	end
end

local function dock(app: any, m: any)
	if m.problem then
		box(app, "problem", "problem redtext", { text = m.problem, role = "alert", ["aria-label"] = m.problem })
	end
	local help = m.help or going.help
	if help then
		local menu = box(app, "help", "menu" .. fading(m.help))
		txt(menu, "title", "strong", "All keys")
		local grid = box(menu, "rows", "menu-rows help-rows")
		for i, row in help do
			local line = box(grid, i, "menu-row")
			txt(line, "key", "menu-key", row[1])
			txt(line, "does", "", row[2])
		end
	end
	local mode = m.mode or going.mode
	if mode and not mode.under then
		mode_box(app, mode, fading(m.mode))
	end
	local foot = box(app, "foot", "foot")
	if m.note and not m.mode then
		el(foot, "note", "span", { class = "accent", text = m.note, role = "status", ["aria-label"] = m.note })
	else
		for i, hint in m.hints do
			local on = press(hint[1])
			el(foot, i, "span", { class = if on then "hint can" else "hint", text = hint[2], on = on })
		end
	end
end

local function pressed(ui: any, ev: any)
	tell(ui, "press", ev.value)
end

local function keep_focus(ui: any, ev: any)
	if string.sub(ev.target or "", 1, #WRITE) ~= WRITE then
		ui.focus(holder)
	end
end

-- What has the keys and the pointer to itself: the board, or the sheet over it.
local function lay(ui: any, key: string, focused: string)
	ui.layer(key, "modal", { focus = focused })
end

local function let_go(ui: any, key: string)
	ui.layer(key, "modal", { trap = "none" })
end

-- ── the sheet ──────────────────────────────────────────────────────────────

-- It looks like `cx:prompt`.

local function sheet_key(parent: any, key: string, cap: string, does: string, value: string?)
	local on = if value then { click = send("press", value) } else nil
	local node = el(parent, key, "span", { class = "sheet-key" .. (if on then " can" else ""), on = on })
	txt(node, "cap", "cap", cap)
	txt(node, "does", "", does)
end

local function sheet_node(name: string): string
	return `sheet{sheets}/sheet/top/grow/{name}`
end

local function draw_sheet(root: any, m: any, class: string)
	local veil = box(root, "sheet" .. sheets, "veil" .. class, {
		on = {
			dismiss = send("leave", ""),
			pointerdown = function(ui: any, ev: any)
				if ev.target == ev.key then
					tell(ui, "leave", "")
				end
			end,
		},
	})
	local sheet = box(veil, "sheet", "board-sheet", { role = "dialog", ["aria-label"] = m.title })
	local top = box(sheet, "top", "sheet-top")
	el(top, "icon", "span", { class = "sheet-icon", icon = m.icon })
	local grow = box(top, "grow", "sheet-grow")
	text_field(grow, "sheet", m.title, m.hint, m.text, {
		input = function(ui: any, text: string)
			tell(ui, "text", text, m.sheet)
		end,
		-- seen as they go down, as a field with lines keeps its Enter; what that adds to the text is not read any more
		keydown = function(ui: any, ev: any)
			if ev.value == "Tab" then
				tell(ui, "press", "tab")
			elseif ev.value == "Enter" and ev.alt and m.other then
				tell(ui, "press", "alt+enter")
			elseif ev.value == "Enter" and not (ev.shift or ev.alt) then
				tell(ui, "press", "enter")
			end
		end,
	})
	txt(top, "esc", "cap", "esc")
	local about = box(sheet, "about", "sheet-about")
	txt(about, "title", "sheet-title", m.title)
	if m.list then
		local on = { click = send("press", "tab") }
		local project = el(about, "list", "span", { class = "sheet-key can", ["aria-label"] = m.list, on = on })
		txt(project, "name", "accent", m.list)
		txt(project, "cap", "cap", "tab")
	end
	local foot = box(sheet, "foot", "sheet-foot")
	sheet_key(foot, "enter", "↵", m.action, "enter")
	if m.other then
		sheet_key(foot, "other", "alt ↵", m.other, "alt+enter")
	end
	sheet_key(foot, "line", "⇧ ↵", "new line")
	sheet_key(foot, "leave", "esc", "close, the text stays")
end

-- ── the board ──────────────────────────────────────────────────────────────

local function draw_banner(app: any, m: any)
	if #m.banner > 0 then
		local node = box(app, "banner", "banner")
		for i, line in m.banner do
			box(node, i, "banner-line", { text = line })
		end
	end
end

-- The list alone, in a block beside a program.
local function draw_beside(root: any, m: any)
	local app = box(root, "app", "app beside", { keys = BESIDE, on = { shortcut = pressed, click = keep_focus } })
	el(app, "keys", "button", { class = "keys", ["aria-label"] = "Board" })
	draw_banner(app, m)
	local body = box(app, "body", "body")
	if m.loaded then
		list(body, m)
	elseif #m.banner == 0 then
		box(body, "wait", "dim", { text = "Reading the cards" })
	end
end

local function draw(root: any, m: any)
	if m.beside then
		draw_beside(root, m)
		return
	end
	local back = box(root, "back", "veil back" .. fading(not m.leaving), {
		on = { dismiss = send("hide", "") }, -- also what bubbles from the field for a comment, which only leaves that field
	})
	local app = kit.place(root, "app", back, "div", {
		class = "app" .. (if m.inside then " inside" else ""),
		keys = CHORDS,
		on = {
			shortcut = pressed,
			keydown = function(ui: any, ev: any)
				if ev.value == "Tab" then -- no node can claim it
					tell(ui, "press", if ev.shift then "shift+tab" else "tab")
				end
			end,
			click = keep_focus,
			pointerup = keep_focus, -- a drag ends without a click
		},
	})
	el(app, "keys", "button", { class = "keys", ["aria-label"] = "Board" })
	if m.paused then
		box(app, "paused", "paused", { text = "Paused, ! to go on", on = press("!") })
	end
	bar(app, m)
	draw_banner(app, m)
	for _, limit in m.limits do
		box(app, "limit:" .. limit.profile, "wait limit", { text = limit.text, ["aria-label"] = limit.text })
	end
	if m.adding then
		local node = box(app, "adding", "", { role = "status", ["aria-label"] = m.adding })
		worker(node, "what", { name = m.adding, active = true })
	end
	local body = box(app, "body", "body")
	if m.loaded then
		list(body, m)
		if m.sel then
			panel(body, m)
		end
	elseif #m.banner == 0 then
		box(body, "wait", "dim", { text = "Reading the cards" })
	end
	dock(app, m)
	local sheet = m.sheet or going.sheet
	if sheet then
		draw_sheet(root, sheet, fading(m.sheet and not m.leaving))
	end
end

local function scroll(ui: any, key: string, by: number, page: boolean)
	local at = tops[key] or { top = 0, page = 400, last = math.huge }
	tops[key] = at
	at.top = math.clamp(at.top + by * (if page then at.page * 0.9 else LINE), 0, at.last)
	if key == keys.live then
		ui.follow(key, at.top >= at.last - 1)
	end
	ui.scroll(key, 0, at.top)
end

local FRAMES: { [string]: (ui: any, frame: any) -> () } = {
	reveal = function(ui, frame)
		if not keys.cards[frame.id] then
			return -- it left the list before this was drawn
		elseif frame.top then
			ui.scroll("app/body/cols", 0, 0)
		elseif frame.column then
			ui.scroll_into_view("app/body/cols/" .. frame.column .. "/head", "nearest")
		end
		ui.scroll_into_view(keys.cards[frame.id], "nearest")
	end,
	moves = function(ui)
		if keys.moves then
			ui.scroll_into_view(keys.moves, "nearest")
		end
	end,
	item = function(ui, frame)
		local key = (keys.card or "") .. "/it" .. frame.at
		if view.has(key) then
			ui.scroll_into_view(key, "nearest")
		end
	end,
	scroll = function(ui, frame)
		local key = if frame.what == "live" then keys.live else keys.card
		if key and view.has(key) then
			scroll(ui, key, frame.by, frame.page)
		end
	end,
}

local function paint(ui: any)
	local m = shown
	again, fresh = false, 0
	view.render(ui, "", nil, draw, m)
	if fresh == PASS then
		again = true
		ui.after(0, function(ui: any)
			if again then
				paint(ui)
			end
		end)
		return
	end
	local lines = #m.banner + #m.limits + (if m.adding then 1 else 0)
	if lines ~= warned then -- the list got another height
		warned = lines
		if m.sel and keys.cards[m.sel] then
			ui.scroll_into_view(keys.cards[m.sel], "nearest")
		end
	end
	for _, frame in frames do
		FRAMES[frame.op](ui, frame)
	end
	frames = {}
end

local function stop_gliding(ui: any)
	for _, key in gliding do
		if view.has(key) then
			ui.motion(key)
		end
	end
	gliding = {}
end

-- For the pass that comes: what is in the list now glides to its new place, or fades when it is gone.
local function glide(ui: any)
	gliding = {}
	for _, column in cols do
		table.insert(gliding, `app/body/cols/{column.id}/head`)
		for _, id in column.ids do
			table.insert(gliding, "app/body/cols/" .. id)
		end
	end
	for _, key in gliding do
		if view.has(key) then
			ui.motion(key, GLIDE)
		end
	end
	glides += 1
	local mine = glides
	ui.after(GLIDE.exit + GLIDE.flip, function(ui: any)
		if glides == mine then
			stop_gliding(ui)
		end
	end)
end

-- Only a change of the cards moves them. What the user asks to see is there at once, as are the first cards.
local function same_view(a: any, b: any): boolean
	return a.loaded and not a.old and a.repo == b.repo and a.show_hidden == b.show_hidden
end

local function render(ui: any, m: any)
	local shown_before, was_shown = shown ~= nil, shown or {}
	if m.beside and m.order == was_shown.order then
		m.cols = nil -- a block is sent whole each time, as more than one window may show it
	end
	local moved = m.cols ~= nil and same_view(was_shown, m)
	if moved then
		glide(ui)
	elseif m.cols or not m.mode ~= not was_shown.mode or not m.help ~= not was_shown.help then
		stop_gliding(ui)
	end
	for name, ms in LEAVE do
		local part = was_shown[name]
		if m[name] then
			going[name] = nil
		elseif part then
			going[name] = part
			ui.after(ms, function(ui: any)
				if going[name] == part then
					going[name] = nil
					paint(ui)
				end
			end)
		end
	end
	if moved then
		going.mode = nil -- it would go along with its card
	end
	if m.sheet and not was_shown.sheet then
		sheets += 1
	end
	local was_holder = holder
	holder = if m.sheet then sheet_node("text") elseif m.writing and m.write then write_field(m.write) else HOLDER
	if m.cols then
		local was, had = rows, ready
		cols, rows, ready, keys.cards = m.cols, {}, {}, {}
		for _, column in cols do
			for _, id in column.ids do
				rows[id], ready[id] = m.rows[id] or was[id], had[id]
			end
		end
	end
	if m.card then
		card = m.card
		drawn += 1
		card_at = drawn
	end
	if m.live then
		live = m.live
		drawn += 1
		live_at = drawn
	end
	for _, frame in m.frames do
		if frame.version > framed then
			framed = frame.version
			table.insert(frames, frame)
		end
	end
	shown = m
	paint(ui)
	if m.beside then
		if m.focus ~= focus then
			ui.focus(holder) -- Tern refuses it while another pane has the focus
		end
	elseif not shown_before then
		lay(ui, "back", holder)
	elseif m.sheet and not was_shown.sheet then
		lay(ui, "sheet" .. sheets, holder)
	elseif m.writing and not was_shown.writing then
		ui.layer(WRITE, "popover", { trap = "none", focus = holder }) -- so that Escape leaves only the field
	elseif m.focus ~= focus or holder ~= was_holder then
		if was_shown.writing and not m.writing and view.has(WRITE) then
			ui.layer(WRITE, "hidden")
		end
		if not m.sheet and was_shown.sheet then
			let_go(ui, "sheet" .. sheets)
		end
		ui.focus(holder)
	end
	focus = m.focus
	version = m.version
end

return {
	mount = function(ui: any, m: any)
		render(ui, m)
	end,
	update = function(ui: any, m: any)
		if m.leaving then
			shown.leaving = true
			paint(ui)
			let_go(ui, "back")
			if shown.sheet then
				let_go(ui, "sheet" .. sheets)
			end
		else
			render(ui, m)
		end
	end,
	event = function(ui: any, ev: any)
		view.event(ui, ev)
	end,
	unmount = function()
		view.reset()
	end,
}
