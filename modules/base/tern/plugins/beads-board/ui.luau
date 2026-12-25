--!strict
-- Draws `actions.model` of ./actions.luau in the popup and sends what the user does to ./window.luau. It holds no state but
-- the parts of the model that are not sent again.
local kit = tern.kit
local el = kit.el
local view = kit.view()

local FOCUS_MS = 100 -- the keys arrive only after something in the popup has the focus
local LINE = 40 -- px that j scrolls
local HOLDER = "app/keys"

-- chord -> what ./actions.luau and ./board.luau call the key
local CHORDS: { [string]: string } = { ["alt+w"] = "alt+w", ["ctrl+d"] = "ctrl+d", ["ctrl+u"] = "ctrl+u" }
for key in string.gmatch("abcdefghijklmnopqrstuvwxyz", ".") do
	CHORDS[key] = key
end
for key in string.gmatch("agjkn", ".") do
	CHORDS["shift+" .. key] = string.upper(key)
end
for key in string.gmatch("{}[]/.?!+-", ".") do
	CHORDS[key] = key
end
for _, key in { "down", "up", "right", "left", "enter", "space" } do
	CHORDS[key] = key
end

local MARK = { closed = "✓", in_progress = "●" }

local rows: { [string]: any } = {}
local cols: { any } = {}
local card: any = nil
local live: any = nil
local drawn = 0 -- counts the cards and lives that arrived, for `memo`
local card_at, live_at = 0, 0
local version = 0
local framed = 0 -- version of the last frame that was done
local warned = 0 -- lines in the banner
local focused = HOLDER -- what has the focus, or gets it back after a click
local keys: { card: string?, live: string?, moves: string?, cards: { [string]: string } } = { cards = {} } -- of nodes
local tops: { [string]: { top: number, page: number, last: number } } = {} -- of what scrolls

-- Every event tells which model was drawn last, so that the next one can leave out what is here.
local function tell(ui: any, what: string, value: string, about: string?)
	ui.send(version .. " " .. (about or ""), what, value)
end

local function send(what: string, value: string): (ui: any) -> ()
	return function(ui)
		tell(ui, what, value)
		ui.focus(focused)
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
			local class = "card " .. row.tone .. (if id == m.sel then " sel" else "")
			local on = { click = send("pick", id) }
			local item = el(cards, id, "div", {
				class = class,
				["aria-label"] = row.title,
				on = on,
				drag = { payload = id, axis = "both" },
			})
			keys.cards[id] = item.key
			if not kit.memo(item, row.version) then
				local main = box(item, "main", "card-main")
				txt(main, "title", "card-title", row.title)
				local meta = box(main, "meta", "meta")
				for i, tag in row.tags do
					txt(meta, i, "tag " .. tag[2], tag[1])
				end
				if row.agent then
					txt(item, "agent", "card-agent", "● " .. row.agent)
				end
			end
			if m.mode and m.mode.under == id then
				local moves = box(cards, "moves", "moves", { ["aria-label"] = m.mode.title })
				keys.moves = moves.key
				menu_rows(moves, m.mode.rows)
			end
		end
	end
end

-- What its worker does, under the open card.
local function live_box(panel: any)
	local node = box(panel, "live", "live-box")
	if kit.memo(node, live_at) then
		return
	end
	local head = live.head
	local top = box(node, "head", "live-head")
	txt(top, "who", if head.state == "finished" then "dim" else "live", "● " .. head.worker)
	txt(top, "state", "dim", head.state or "")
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
	if head.state ~= "finished" then
		local write = box(node, "write", "live-write", { on = { click = send("write", "") } })
		txt(write, "text", "", "Write to the worker")
		txt(write, "key", "menu-key", "Space c")
	end
end

local function card_parts(parts: any, working: boolean, at: number?)
	box(parts, "title", "panel-title", { text = card.title })
	box(parts, "sub", "dim sub", { text = card.sub, ["aria-label"] = card.sub })
	if card.red then
		box(parts, "red", "redtext", { text = card.red })
	end
	if card.wait then
		box(parts, "wait", "wait", { text = card.wait })
	end
	if card.review then
		txt(box(parts, "review", "meta"), "tag", "tag", card.review)
	end
	if card.agent and not working then
		box(parts, "agent", "live", { text = "● " .. card.agent })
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
	if not kit.memo(parts, `{card_at} {working} {at}`) then
		card_parts(parts, working, at)
	end
	if working then
		live_box(node)
	end
end

local FIELD_KEYS = {
	up = "up",
	down = "down",
	enter = "enter",
	["ctrl+s"] = "enter",
	["ctrl+enter"] = "enter",
	["ctrl+g"] = "leave",
}

-- The text field of every mode. A field with lines keeps its own Enter and arrows, and no field gives away Tab, so
-- these are seen as they go down; what Enter adds to the text is not read any more then.
local tabbed = false -- Tab was pressed, so the focus is about to leave the field

local function text_field(parent: any, field: any)
	local node = kit.field(parent, "text " .. field.key, {
		class = "field" .. (if field.lines then " lines" else ""),
		value = field.text,
		placeholder = field.placeholder,
		["aria-label"] = field.placeholder or "Text",
		keys = FIELD_KEYS,
		on = {
			input = function(ui: any, ev: any)
				tell(ui, "text", ev.value, field.key)
			end,
			shortcut = function(ui: any, ev: any)
				tell(ui, "press", ev.value)
			end,
			keydown = function(ui: any, ev: any)
				if ev.value == "Tab" then
					tell(ui, "press", if ev.shift then "shift+tab" else "tab")
					tabbed = true
				elseif ev.value == "Enter" and field.lines and not (ev.shift or ev.alt or ev.primary) then
					tell(ui, "press", "enter")
				end
			end,
			blur = function(ui: any)
				if tabbed then
					tabbed = false
					ui.focus(focused)
				end
			end,
		},
	}, field.lines)
	focused = node.key
end

local function mode_box(app: any, mode: any)
	local node = box(app, "mode", "menu", { role = "dialog", ["aria-label"] = mode.title })
	box(node, "title", "strong title", { text = mode.title })
	if mode.hint then
		txt(node, "hint", "wait", mode.hint)
	end
	if mode.list then
		local project = box(node, "list", "project", { ["aria-label"] = mode.list, on = press("tab") })
		txt(project, "name", "accent", "Project: " .. mode.list)
		txt(project, "how", "dim", "Tab changes it")
	end
	if mode.field then
		text_field(node, mode.field)
	end
	if mode.rows then
		menu_rows(box(node, "rows", "menu-rows" .. (if mode.wide then " wide" else "")), mode.rows)
	end
	if mode.choices then
		local choices = box(node, "choices", "choices")
		for i, row in mode.choices do
			local class = "menu-row can choice" .. (if row.at then " at" else "") .. (if row.on then " on" else "")
			local on = { click = send("choose", tostring(i)) }
			local line = box(choices, i, class, { ["aria-label"] = row.label, on = on })
			txt(line, "on", "menu-key", if row.on then "✓" else "")
			txt(line, "label", "", row.label)
		end
	end
end

local function dock(app: any, m: any)
	if m.problem then
		box(app, "problem", "problem redtext", { text = m.problem, role = "alert", ["aria-label"] = m.problem })
	end
	if m.help then
		local menu = box(app, "help", "menu")
		txt(menu, "title", "strong", "All keys")
		local grid = box(menu, "rows", "menu-rows help-rows")
		for i, row in m.help do
			local line = box(grid, i, "menu-row")
			txt(line, "key", "menu-key", row[1])
			txt(line, "does", "", row[2])
		end
	end
	if m.mode and not m.mode.under then
		mode_box(app, m.mode)
	end
	local foot = box(app, "foot", "foot")
	if m.typing then
		txt(foot, "slash", "accent", "/")
		focused = el(foot, "query", "input", {
			class = "query",
			value = m.query,
			placeholder = "Search the titles",
			keys = { enter = "enter" },
			on = {
				input = function(ui: any, ev: any)
					tell(ui, "search", ev.value)
				end,
				shortcut = send("searched", ""),
			},
		}).key
		txt(foot, "how", "dim", "Enter goes to the first match")
	elseif m.note and not m.mode then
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

local function keep_focus(ui: any)
	ui.focus(focused)
end

local function draw(root: any, m: any)
	local writes = m.typing or (m.mode ~= nil and m.mode.field ~= nil)
	focused = HOLDER
	local app = box(root, "app", "app" .. (if m.inside then " inside" else ""), {
		keys = if writes then nil else CHORDS,
		on = {
			shortcut = pressed,
			click = if writes then nil else keep_focus,
			pointerup = if writes then nil else keep_focus, -- a drag ends without a click
		},
	})
	el(app, "keys", "button", { class = "keys", ["aria-label"] = "Board" })
	if m.paused then
		box(app, "paused", "paused", { text = "Paused, ! to go on", on = press("!") })
	end
	bar(app, m)
	if #m.banner > 0 then
		local node = box(app, "banner", "banner")
		for i, line in m.banner do
			box(node, i, "banner-line", { text = line })
		end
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

local function render(ui: any, m: any)
	if m.cols then
		local was = rows
		cols, rows, keys.cards = m.cols, {}, {}
		for _, column in cols do
			for _, id in column.ids do
				rows[id] = m.rows[id] or was[id]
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
	local before = focused
	view.render(ui, "", nil, draw, m)
	if #m.banner ~= warned then -- the list got another height
		warned = #m.banner
		if m.sel and keys.cards[m.sel] then
			ui.scroll_into_view(keys.cards[m.sel], "nearest")
		end
	end
	for _, frame in m.frames do
		if frame.version > framed then
			framed = frame.version
			FRAMES[frame.op](ui, frame)
		end
	end
	if focused ~= before then
		ui.focus(focused)
	end
	version = m.version
end

return {
	mount = function(ui: any, m: any)
		render(ui, m)
		ui.after(FOCUS_MS, keep_focus)
	end,
	update = render,
	event = function(ui: any, ev: any)
		view.event(ui, ev)
	end,
	unmount = function()
		view.reset()
	end,
}
