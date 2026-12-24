--!strict
-- The board holds no rules: it shows what `dispatch watch` prints, one JSON object per line and change.
local dispatch = require("./dispatch")
local ui = tern.ui

local COLUMNS = {
	{ "todo", "Todo" },
	{ "mine", "Mine" },
	{ "planning", "Planning" },
	{ "planned", "Planned" },
	{ "open", "Open" },
	{ "in_progress", "In progress" },
	{ "blocked", "Blocked" },
	{ "deferred", "Deferred" },
	{ "in_review", "In review" },
	{ "closed", "Closed" },
	{ "dropped", "Dropped" },
}
local NAME: { [string]: string } = {}
for _, column in COLUMNS do
	NAME[column[1]] = column[2]
end
local HIDDEN = { closed = true, dropped = true }

local RETRY_MS = 5000
local NARROW = 100 -- columns of text; below this the open card is shown under its row
local HALF_PAGE = 6 -- cards

type Card = { [string]: any }
type State = {
	cards: { Card },
	errors: { any },
	stopped: { string },
	loaded: boolean,
	lost: string?, -- why the cards are old
	child: Child?,
	retry: TimerHandle?,
	closed: boolean,

	repo: string?, -- nil: all
	show_hidden: boolean,
	-- made from the fields above by `arrange`
	list: { Card },
	at: number, -- place of the selected card in `list`
	count: { [string]: number },
	repos: { string },
	need: number,

	sel: string?,
	inside: boolean,
	item: number,
	query: string,
	typing: boolean,
	pending: string?,
	menu: ("card" | "help")?,
	note: string?,
}

-- What `ui.el` makes. The functions of `ui` copy all children on every level: 30 ms a key with 200 cards.
local function el(class: string, key: string, children: { Node }, props: { [string]: any }?): Node
	local p: { [string]: any } = props or {}
	p.tag, p.class, p.key = "div", class, key
	return { k = "el", p = p, c = children } :: any
end

-- The list and the open card scroll on their own, so the bar and its warnings stay on top.
local function scroller(key: string, children: { Node }): Node
	return { k = "scroll", p = { key = key, max = { h = 1 } }, c = children } :: any
end

local function txt(class: string, text: string): Node
	return { k = "el", p = { tag = "span", class = class, text = text } } :: any
end

local function plural(n: number, word: string): string
	return n .. " " .. word .. (if n == 1 then "" else "s")
end

local function selected(s: State): Card?
	return s.list[s.at]
end

local function hit(s: State, card: Card): boolean
	return s.query ~= "" and string.find(string.lower(card.title), string.lower(s.query), 1, true) ~= nil
end

-- Node ids are paths joined with dots.
local function key_of(id: string): string
	return (string.gsub(id, "%.", "_"))
end

local function arrange(s: State)
	local repos: { [string]: boolean } = {}
	s.list, s.count, s.repos, s.need = {}, {}, {}, 0
	for _, card in s.cards do
		if not repos[card.repo] then
			repos[card.repo] = true
			table.insert(s.repos, card.repo)
		end
	end
	table.sort(s.repos)
	if s.repo and not repos[s.repo] and s.loaded then
		s.repo = nil
	end
	local found: number? = nil
	for _, card in s.cards do
		if s.repo == nil or card.repo == s.repo then
			s.count[card.column] = (s.count[card.column] or 0) + 1
			if card.red then
				s.need += 1
			end
			if s.show_hidden or not HIDDEN[card.column] then
				table.insert(s.list, card)
				if card.id == s.sel then
					found = #s.list
				end
			end
		end
	end
	if not found then
		s.inside, s.item = false, 1
	end
	s.at = found or math.clamp(s.at, 1, math.max(1, #s.list))
	local card = selected(s)
	s.sel = if card then card.id else s.sel
	s.item = math.clamp(s.item, 1, if card then math.max(1, #card.items) else 1)
end

local function reveal(s: State, cx: BlockCx)
	local card = selected(s)
	if card then
		-- the first card brings the name of its column along
		local id = "main.app.body.cols.all." .. card.column .. (if s.at == 1 then "" else ".rows." .. key_of(card.id))
		cx:frame({ { "reveal", id, "nearest" } })
	end
end

local function pick(s: State, cx: BlockCx, at: number)
	s.at = math.clamp(at, 1, math.max(1, #s.list))
	local card = selected(s)
	s.sel = if card then card.id else nil
	s.inside, s.item = false, 1
	reveal(s, cx)
end

-- ── the cards ──────────────────────────────────────────────────────────────

local function watch(s: State, cx: BlockCx)
	local said = ""
	local function lose(why: string)
		s.child = nil
		if s.closed then
			return
		end
		s.lost = why
		s.retry = tern.timer(RETRY_MS, function()
			watch(s, cx)
		end)
		cx:render()
		reveal(s, cx)
	end
	local ok, child = pcall(tern.process.spawn, { dispatch, "watch" }, {
		stdout = function(line: string)
			local read, board = pcall(tern.json.decode, line)
			if s.closed or not read or type(board) ~= "table" or not board.cards then
				return
			end
			s.cards, s.errors, s.stopped = board.cards, board.errors, board.stopped
			s.loaded, s.lost = true, nil
			arrange(s)
			cx:render()
			if not s.inside then
				reveal(s, cx)
			end
		end,
		stderr = function(line: string)
			if line ~= "" then
				said = line
			end
		end,
		exit = function()
			lose(if said == "" then "`dispatch watch` ended" else said)
		end,
	})
	if ok then
		s.child = child
	else
		lose(tostring(child))
	end
end

-- ── what can be done with the selected card (Space) ────────────────────────

type Action =
	{ key: string, name: string, can: (card: Card) -> boolean, run: (s: State, cx: BlockCx, card: Card) -> () }

local function has_pr(card: Card): boolean
	return card.pr ~= nil
end

local ACTIONS: { Action } = {
	{
		key = "x",
		name = "Open the pull request",
		can = has_pr,
		run = function(s, cx, card)
			cx:open(card.pr.url)
			s.note = "Opened pull request " .. card.pr.number
		end,
	},
	{
		key = "y",
		name = "Copy the link of the pull request",
		can = has_pr,
		run = function(s, cx, card)
			cx:copy(card.pr.url)
			s.note = "Copied " .. card.pr.url
		end,
	},
}

local function act(s: State, cx: BlockCx, key: string)
	s.menu = nil
	local card = selected(s)
	for _, action in ACTIONS do
		if card and action.key == key and action.can(card) then
			action.run(s, cx, card)
		end
	end
end

-- ── moving around ──────────────────────────────────────────────────────────

local function seek(s: State, cx: BlockCx, by: number, test: (Card) -> boolean)
	for i = 1, #s.list do
		local at = (s.at - 1 + by * i) % #s.list + 1
		if test(s.list[at]) then
			pick(s, cx, at)
			return
		end
	end
	s.note = "Nothing found"
end

local function next_column(s: State, cx: BlockCx, by: number)
	local card = selected(s)
	if not card then
		return
	end
	local firsts: { number } = {}
	local now = 1
	for i, other in s.list do
		if i == 1 or s.list[i - 1].column ~= other.column then
			table.insert(firsts, i)
			if other.column == card.column then
				now = #firsts
			end
		end
	end
	pick(s, cx, firsts[math.clamp(now + by, 1, #firsts)])
end

local function narrow(cx: BlockCx): boolean
	return cx.cols < NARROW
end

local function panel_parts(card: Card): string
	return "main.app.body.panel." .. key_of(card.id) .. ".parts"
end

-- Inside a card: from question to question, or the text itself when there are none.
local function step(s: State, cx: BlockCx, by: number, half_page: boolean)
	local card = selected(s)
	if not s.inside then
		pick(s, cx, s.at + by * (if half_page then HALF_PAGE else 1))
	elseif card and #card.items > 0 and not half_page then
		s.item = math.clamp(s.item + by, 1, #card.items)
		cx:frame({ { "reveal", panel_parts(card) .. ".it" .. s.item, "nearest" } })
	elseif card then
		local how = (if half_page then "page-" else "line-") .. (if by > 0 then "down" else "up")
		cx:frame({ { "scroll", panel_parts(card), how } })
	end
end

local function red(card: Card): boolean
	return card.red ~= nil
end

local KEYS: { [string]: (s: State, cx: BlockCx) -> () } = {
	j = function(s, cx)
		step(s, cx, 1, false)
	end,
	k = function(s, cx)
		step(s, cx, -1, false)
	end,
	["}"] = function(s, cx)
		next_column(s, cx, 1)
	end,
	["{"] = function(s, cx)
		next_column(s, cx, -1)
	end,
	gg = function(s, cx)
		pick(s, cx, 1)
	end,
	G = function(s, cx)
		pick(s, cx, #s.list)
	end,
	l = function(s)
		s.inside = selected(s) ~= nil
	end,
	h = function(s, cx)
		s.inside = false
		reveal(s, cx)
	end,
	["]r"] = function(s, cx)
		seek(s, cx, 1, red)
	end,
	["[r"] = function(s, cx)
		seek(s, cx, -1, red)
	end,
	n = function(s, cx)
		seek(s, cx, 1, function(card)
			return hit(s, card)
		end)
	end,
	N = function(s, cx)
		seek(s, cx, -1, function(card)
			return hit(s, card)
		end)
	end,
	["/"] = function(s)
		s.typing, s.query = true, ""
	end,
	r = function(s, cx)
		local card = selected(s)
		s.repo = if s.repo == nil and card then card.repo else nil
		arrange(s)
		reveal(s, cx)
	end,
	["."] = function(s, cx)
		s.show_hidden = not s.show_hidden
		arrange(s)
		reveal(s, cx)
	end,
	["?"] = function(s, cx)
		s.menu = "help"
		reveal(s, cx)
	end,
	[" "] = function(s, cx)
		s.menu = if selected(s) then "card" else nil
		reveal(s, cx)
	end,
}
local PREFIX = { g = true, ["]"] = true, ["["] = true }
local SAME = { down = "j", up = "k", right = "l", enter = "l", left = "h", space = " " }

local HELP = {
	{ "j k", "next, previous card" },
	{ "{ }", "previous, next column" },
	{ "gg G", "first, last card" },
	{ "ctrl+d ctrl+u", "half a page down, up" },
	{ "l Enter", "into the card" },
	{ "h Esc", "out of the card" },
	{ "]r [r", "next, previous card that needs you" },
	{ "/", "search the titles" },
	{ "n N", "next, previous match" },
	{ "r", "only this project, or all" },
	{ ".", "show or hide Closed and Dropped" },
	{ "Space", "what you can do with the card" },
	{ "?", "all keys" },
}

-- ── the view ───────────────────────────────────────────────────────────────

local function auto_text(auto: any): string
	local last = auto.steps[#auto.steps] or ""
	local hosts = auto.hosts or {}
	return "auto " .. last .. (if last == "deploy" and #hosts > 0 then " " .. table.concat(hosts, " ") else "")
end

local function labels(card: Card): { Node }
	local out = { txt("tag", card.repo) }
	for _, tag in card.tags do
		table.insert(out, txt("tag", tag))
	end
	if card.auto then
		table.insert(out, txt("tag", "auto"))
	end
	if card.pr then
		table.insert(out, txt("tag", "PR " .. card.pr.number))
	end
	if #card.tasks > 0 then
		local done = 0
		for _, task in card.tasks do
			if task.state == "closed" then
				done += 1
			end
		end
		table.insert(out, txt("tag", done .. " of " .. plural(#card.tasks, "task")))
	end
	if #card.items > 0 then
		table.insert(out, txt("tag asks", plural(#card.items, "question")))
	end
	if card.wait then
		table.insert(out, txt("tag waits", card.wait))
	end
	return out
end

local function card_node(s: State, card: Card): Node
	local class = "card"
		.. (if card.id == s.sel then " sel" else "")
		.. (if card.red then " red" elseif card.wait then " yellow" else "")
		.. (if hit(s, card) then " hit" else "")
	local parts = { el("card-main", "main", { txt("card-title", card.title), el("meta", "meta", labels(card)) }) }
	if card.agent then
		table.insert(parts, txt("card-agent", "● " .. card.agent.name))
	end
	return el(class, key_of(card.id), parts, { actions = { click = "pick=" .. card.id } })
end

local MARK = { closed = "✓", in_progress = "●" }

local function panel(s: State, card: Card): Node
	local sub = NAME[card.column] .. "  ·  " .. card.repo
	if card.pr then
		sub ..= "  ·  pull request " .. card.pr.number
	end
	if card.auto then
		sub ..= "  ·  " .. auto_text(card.auto)
	end
	local parts = { el("panel-title", "title", { txt("", card.title) }), el("dim", "sub", { txt("", sub) }) }
	local function add(class: string, key: string, text: string?)
		if text and text ~= "" then
			table.insert(parts, el(class, key, { txt("", text) }))
		end
	end
	add("redtext", "red", card.red)
	add("wait", "wait", card.wait)
	if card.agent then
		add("live", "agent", "● " .. card.agent.name .. (if card.agent.state then "  " .. card.agent.state else ""))
	end
	if (card.desc or "") == "" then
		add("dim", "desc", "No description")
	else
		table.insert(parts, el("desc", "desc", { ui.md(card.desc) }))
	end
	for i, item in card.items do
		local on = s.inside and s.item == i
		local lines = { el("item-says", "says", { txt("dim", item.from or ""), txt("", item.says or "") }) }
		if item.verdict then
			table.insert(lines, el("dim", "verdict", { txt("", item.verdict) }))
		end
		if item.skip or item.answer then
			table.insert(lines, el("item-answer", "answer", { txt("", if item.skip then "Skipped" else item.answer) }))
		end
		table.insert(
			parts,
			el("item" .. (if on then " on" else "") .. (if item.skip then " skip" else ""), "it" .. i, lines)
		)
	end
	local tasks, comments = {}, {}
	for i, task in card.tasks do
		table.insert(
			tasks,
			el("task " .. task.state, "t" .. i, { txt("mark", MARK[task.state] or "○"), txt("", task.title) })
		)
	end
	for i, comment in card.comments do
		table.insert(
			comments,
			el("comment", "c" .. i, {
				el(
					"comment-head",
					"head",
					{ txt("strong", comment.who), txt("dim", string.sub(comment.when or "", 1, 10)) }
				),
				ui.md(comment.text),
			})
		)
	end
	if #tasks > 0 then
		table.insert(parts, el("tasks", "tasks", tasks))
	end
	if #comments > 0 then
		table.insert(parts, el("comments", "comments", comments))
	end
	-- keyed by the card: another card starts at its top
	return el(
		"panel" .. (if s.inside then " inside" else ""),
		"panel",
		{ scroller(key_of(card.id), { el("parts", "parts", parts) }) }
	)
end

local function banner(s: State): Node?
	local lines: { Node } = {}
	local function say(text: string)
		table.insert(lines, el("banner-line", tostring(#lines), { txt("", text) }))
	end
	if s.lost then
		say(
			(if s.loaded then "Not connected, these cards may be old. " else "Not connected. ")
				.. "Trying again. "
				.. s.lost
		)
	end
	for _, e in s.errors do
		say((if e.list then "The list " .. e.list .. " cannot be read: " else "The lists cannot be read: ") .. e.error)
	end
	for _, profile in s.stopped do
		say("The dispatcher " .. profile .. " is stopped, no work starts")
	end
	return if #lines > 0 then el("banner", "banner", lines) else nil
end

local function bar(s: State): Node
	local tabs = {}
	local function tab(name: string, value: string, on: boolean)
		table.insert(
			tabs,
			ui.el("button", {
				key = "r" .. #tabs,
				class = "tab" .. (if on then " on" else ""),
				text = name,
				actions = { click = "repo=" .. value },
			})
		)
	end
	tab("All projects", "", s.repo == nil)
	for _, repo in s.repos do
		tab(repo, repo, s.repo == repo)
	end
	local parts = { el("tabs", "tabs", tabs) }
	if s.loaded then
		local class = if s.need > 0 then "need redtext" else "need dim"
		table.insert(parts, txt(class, if s.need == 1 then "1 needs you" else s.need .. " need you"))
	end
	return el("bar", "bar", parts)
end

local function menu(class: string, title: string, rows: { { string } }, clickable: boolean): Node
	local out = {}
	for _, row in rows do
		table.insert(
			out,
			el(
				"menu-row",
				"k" .. #out,
				{ txt("menu-key", row[1]), txt("", row[2]) },
				{ actions = if clickable then { click = "act=" .. row[1] } else nil }
			)
		)
	end
	return el(class, "menu", { txt("strong", title), el("menu-rows", "rows", out) })
end

local function dock(s: State): Node
	local out = {}
	local card = selected(s)
	if s.menu == "help" then
		table.insert(out, menu("menu help", "All keys", HELP, false))
	elseif s.menu == "card" and card then
		local rows = {}
		for _, action in ACTIONS do
			if action.can(card) then
				table.insert(rows, { action.key, action.name })
			end
		end
		table.insert(
			out,
			menu("menu", if #rows > 0 then card.title else "Nothing to do with this card here", rows, true)
		)
	end
	local foot
	local lost = if s.lost and s.loaded then txt("wait", "Not connected") else nil
	if s.typing then
		foot = { txt("accent", "/" .. s.query .. "▏"), txt("dim", "Enter first match   Esc leave") }
	elseif s.note then
		foot = { txt("accent", s.note) }
	elseif s.menu then
		foot = { txt("dim", "Esc close") }
	elseif s.inside then
		foot = {
			txt(
				"dim",
				(if card and #card.items > 0 then "j k question" else "j k scroll")
					.. "   ctrl+d ctrl+u page   Space actions   h back   ? all keys"
			),
		}
	else
		foot = {
			txt("dim", "j k   { } column   ]r next red   l open   / search   r project   Space actions   ? all keys"),
		}
	end
	if lost then
		table.insert(foot, 1, lost)
	end
	table.insert(out, el("foot", "foot", foot))
	return ui.col(out)
end

local function view(s: State, cx: BlockCx): BlockView
	local rows: { [string]: { Node } } = {}
	local card = selected(s)
	local below = narrow(cx)
	for _, other in s.list do
		local column = rows[other.column] or {}
		rows[other.column] = column
		table.insert(column, card_node(s, other))
	end
	local sections = {}
	for _, column in COLUMNS do
		local id = column[1]
		local n = s.count[id] or 0
		local head = {
			txt("strong", column[2]),
			txt("dim", n .. (if HIDDEN[id] and not s.show_hidden and n > 0 then "  hidden" else "")),
		}
		table.insert(
			sections,
			el(
				"sec" .. (if n == 0 then " empty" else ""),
				id,
				{ el("sec-head", "head", head), el("rows", "rows", rows[id] or {}) }
			)
		)
	end
	local body = {}
	if below and s.inside and card then
		body = { panel(s, card) }
	else
		body = { el("cols", "cols", { scroller("all", sections) }) }
		if card and not below then
			table.insert(body, panel(s, card))
		end
	end
	local app = { bar(s) }
	local says = banner(s)
	if says then
		table.insert(app, says)
	end
	if s.loaded or not s.lost then
		table.insert(
			app,
			if s.loaded
				then el("body" .. (if below then " narrow" else ""), "body", body)
				else el("dim", "wait", { txt("", "Reading the cards") })
		)
	end
	return { main = { k = "col", p = {}, c = { el("app", "app", app) } } :: any, dock = dock(s) }
end

local function typed(s: State, cx: BlockCx, key: Key)
	if key.name == "escape" then
		s.typing, s.query = false, ""
	elseif key.name == "enter" then
		s.typing = false
		local card = selected(s)
		if s.query ~= "" and not (card and hit(s, card)) then
			KEYS.n(s, cx)
		end
	elseif key.name == "backspace" then
		local at = utf8.offset(s.query, -1)
		s.query = if at then string.sub(s.query, 1, at - 1) else ""
	elseif key.text and not key.ctrl and not key.alt and not key.meta then
		s.query ..= string.gsub(key.text, "%c", "")
	end
end

tern.block.define("board", {
	font = "sans",
	init = function(cx, _args, saved)
		local old = saved or {}
		local s: State = {
			cards = {},
			errors = {},
			stopped = {},
			loaded = false,
			closed = false,
			repo = old.repo,
			show_hidden = old.show_hidden == true,
			list = {},
			at = 1,
			count = {},
			repos = {},
			need = 0,
			sel = old.sel,
			inside = false,
			item = 1,
			query = "",
			typing = false,
		}
		watch(s, cx)
		return s
	end,
	unmount = function(s: State)
		s.closed = true
		if s.retry then
			s.retry:cancel()
		end
		if s.child then
			s.child:kill()
		end
	end,
	save = function(s: State)
		return { sel = s.sel, repo = s.repo, show_hidden = s.show_hidden }
	end,
	title = function(s: State)
		return if s.need > 0 then "Board (" .. s.need .. ")" else "Board"
	end,
	view = view,
	event = function(s: State, ev, cx)
		if ev.ev ~= "action" then
			return
		end
		s.note = nil
		if ev.act == "pick" then
			s.menu = nil
			for i, card in s.list do
				if card.id == ev.value then
					pick(s, cx, i)
				end
			end
		elseif ev.act == "repo" then
			s.repo = if ev.value ~= "" then ev.value else nil
			arrange(s)
			reveal(s, cx)
		elseif ev.act == "act" then
			act(s, cx, ev.value)
		end
	end,
	key = function(s: State, key: Key, cx)
		if s.typing then
			typed(s, cx, key)
			return true
		end
		-- Tern gives Ctrl of a PC keyboard as `meta` in some windows
		if (key.ctrl or key.meta) and (key.name == "d" or key.name == "u") then
			step(s, cx, if key.name == "d" then 1 else -1, true)
			return true
		end
		if key.ctrl or key.alt or key.meta then
			return false
		end
		s.note = nil
		local pressed = SAME[key.name] or key.text or key.name
		if s.menu then
			if s.menu == "card" and key.name ~= "escape" then
				act(s, cx, pressed)
			end
			s.menu = nil
			return true
		end
		if key.name == "escape" then
			s.pending = nil
			if s.inside then
				KEYS.h(s, cx)
			else
				s.query = ""
			end
			return true
		end
		if s.pending then
			pressed = s.pending .. pressed
			s.pending = nil
		elseif PREFIX[pressed] then
			s.pending = pressed
			return false
		end
		local run = KEYS[pressed]
		if run then
			run(s, cx)
		end
		return true
	end,
})
