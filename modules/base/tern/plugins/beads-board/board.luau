--!strict
-- What the board shows and how to move around in it, without Tern. ./actions.luau adds all that changes a card.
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
local board = {}

board.NAME = {} :: { [string]: string }
local NAME = board.NAME
for _, column in COLUMNS do
	NAME[column[1]] = column[2]
end
local HIDDEN = { closed = true, dropped = true }

local LINES = 200 -- of a worker that are shown
local HALF_PAGE = 6 -- cards

export type Card = { [string]: any }
-- What ./ui.luau scrolls after it has drawn: `reveal` a card, or `scroll` the open card or its worker.
type Frame = { op: string, [string]: any }
type Row = { version: number, same: string, row: any }
-- What the worker of the open card does, from `dispatch follow`.
type Live = {
	id: string,
	head: any?, -- the worker, its state and what it has not read yet
	lines: { any },
	lost: string?, -- why the lines are old
}
-- What takes the keys instead of the cards: a menu, a question or a text. `id`: the card it is about.
export type Mode = { kind: string, id: string?, [string]: any }
-- A move that is shown before `dispatch` did it.
export type Move = { from: string, to: string, done: boolean, undo: boolean }
-- What ./window.luau does for the board. `open` shows a program of the card, or the pane it is in; else it says why not.
export type Does = {
	run: (args: { string }, stdin: string?, done: (status: number, out: string, err: string) -> ()) -> (),
	after: (ms: number, act: () -> ()) -> () -> (), -- returns what stops it
	draw: () -> (),
	failed: (why: string) -> (),
	open: (what: string, card: string, pane: string?) -> string?,
	url: (url: string) -> (),
	copy: (text: string) -> (),
}
type Sent = { version: number, rows: { [string]: number }, cols: any?, card: Card?, live: Live? }
export type State = {
	does: Does,
	cards: { Card },
	errors: { any },
	stopped: { string },
	paused: string?,
	pausing: boolean, -- asked for, and `dispatch watch` does not say it yet
	workers: { running: number, limit: number, most: number, waits: string? }?,
	limit: number?, -- the number of workers asked for, until `dispatch workers` answered
	setting: boolean, -- `dispatch workers` runs
	lists: { { name: string, repo: string } },
	here: string, -- the folder of the pane under the popup
	loaded: boolean,
	old: boolean, -- the cards are from before the popup was opened
	lost: string?, -- why the cards are old

	repo: string?, -- nil: all
	show_hidden: boolean,
	query: string,
	-- made from the fields above by `arrange`
	list: { Card },
	at: number, -- place of the selected card in `list`
	cols: { any },
	rows: { [string]: Row },
	repos: { string },
	need: number,

	sel: string?,
	inside: boolean,
	item: number,
	typing: boolean,
	help: boolean,
	pending: string?,
	note: string?,
	live: Live?,
	mode: Mode?,
	problem: string?, -- why the last command failed

	presses: number,
	moving: { [string]: Move },
	moved: { string }, -- for undo, the last one at the end
	drafts: { [string]: { text: string, skip: boolean } }, -- changed answers, by question
	texts: { [string]: string }, -- texts that were not sent, by the key of their mode
	sending: { [string]: boolean }, -- cards whose answers are on their way
	follow: string?, -- select this card as soon as it is in the list

	versions: number, -- the last one given to a row, a line, a frame or a model
	sent: Sent, -- what the bundle has drawn, so that `model` leaves it out
	tried: Sent, -- the last model; Tern skips a model when the next one comes quickly
	frames: { Frame },
}

local function nothing_sent(): Sent
	return { version = 0, rows = {} }
end

function board.new(does: Does): State
	return {
		does = does,
		cards = {},
		errors = {},
		stopped = {},
		pausing = false,
		setting = false,
		lists = {},
		here = "",
		loaded = false,
		old = false,
		show_hidden = false,
		query = "",
		list = {},
		at = 1,
		cols = {},
		rows = {},
		repos = {},
		need = 0,
		inside = false,
		item = 1,
		typing = false,
		help = false,
		presses = 0,
		moving = {},
		moved = {},
		drafts = {},
		texts = {},
		sending = {},
		versions = 0,
		sent = nothing_sent(),
		tried = nothing_sent(),
		frames = {},
	}
end

function board.plural(n: number, word: string): string
	return n .. " " .. word .. (if n == 1 then "" else "s")
end

local plural = board.plural

function board.selected(s: State): Card?
	return s.list[s.at]
end
local selected = board.selected

function board.card_of(s: State, id: string?): Card?
	for _, card in s.cards do
		if card.id == id then
			return card
		end
	end
	return nil
end

-- The answer as it would be sent: the suggested one until the user changes it.
function board.reply(s: State, item: any): (string, boolean)
	local draft = s.drafts[item.id]
	if draft then
		return draft.text, draft.skip
	end
	return item.answer or "", item.skip == true
end

local function hit(s: State, card: Card): boolean
	return s.query ~= "" and string.find(string.lower(card.title), string.lower(s.query), 1, true) ~= nil
end

local function red(card: Card): boolean
	return card.red ~= nil
end

-- ── the rows of the list ───────────────────────────────────────────────────

-- { text, class }
local function tags_of(card: Card): { { string } }
	local out = { { card.repo, "" } }
	local function add(text: string, class: string?)
		table.insert(out, { text, class or "" })
	end
	for _, tag in card.tags do
		add(tag)
	end
	if card.auto then
		add("auto: " .. (card.auto.steps[#card.auto.steps] or ""))
	end
	if card.profile.override then
		add("profile " .. card.profile.name)
	end
	if card.pr then
		add("PR " .. card.pr.number)
	end
	if #card.tasks > 0 then
		local done = 0
		for _, task in card.tasks do
			if task.state == "closed" then
				done += 1
			end
		end
		add(done .. " of " .. plural(#card.tasks, "task"))
	end
	if #card.items > 0 then
		add(plural(#card.items, "question"), "asks")
	end
	if card.wait then
		add(card.wait, "waits")
	end
	if card.review then
		add(card.review)
	end
	return out
end

-- Keeps the row, and its version, of a card that looks the same.
local function row_of(s: State, card: Card, was: Row?): Row
	local tags = tags_of(card)
	local tone = (if card.red then "red" elseif card.wait then "yellow" else "")
		.. (if hit(s, card) then " hit" else "")
	local agent = if card.agent then card.agent.name else nil
	local parts = { card.title, tone, agent or "" }
	for _, tag in tags do
		table.insert(parts, tag[1])
		table.insert(parts, tag[2])
	end
	local same = table.concat(parts, "\0")
	if was and was.same == same then
		return was
	end
	s.versions += 1
	return {
		version = s.versions,
		same = same,
		row = { version = s.versions, title = card.title, tone = tone, agent = agent, tags = tags },
	}
end

function board.arrange(s: State)
	local repos: { [string]: boolean } = {}
	local rows = s.rows
	s.list, s.cols, s.rows, s.repos, s.need = {}, {}, {}, {}, 0
	s.sent.card = nil -- it may have changed in place
	local wanted = board.card_of(s, s.follow)
	if wanted and (s.show_hidden or not HIDDEN[wanted.column]) then
		s.sel, s.follow, s.inside, s.item = wanted.id, nil, false, 1
		s.repo = if s.repo then wanted.repo else nil
	end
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
	local columns: { [string]: { Card } } = {}
	for _, column in COLUMNS do
		columns[column[1]] = {}
	end
	for _, card in s.cards do
		if s.repo == nil or card.repo == s.repo then
			table.insert(columns[card.column], card)
			if card.red then
				s.need += 1
			end
		end
	end
	local found: number? = nil
	for _, column in COLUMNS do
		local id = column[1]
		local hidden = HIDDEN[id] and not s.show_hidden
		local ids = {}
		if not hidden then
			for _, card in columns[id] do
				s.rows[card.id] = row_of(s, card, rows[card.id])
				table.insert(ids, card.id)
				table.insert(s.list, card)
				if card.id == s.sel then
					found = #s.list
				end
			end
		end
		local n = #columns[id]
		table.insert(s.cols, { id = id, name = column[2], n = n, hidden = hidden and n > 0, ids = ids })
	end
	if not found then
		s.inside, s.item = false, 1
	end
	s.at = found or math.clamp(s.at, 1, math.max(1, #s.list))
	local card = selected(s)
	s.sel = if card then card.id else s.sel
	s.item = math.clamp(s.item, 1, if card then math.max(1, #card.items) else 1)
end
local arrange = board.arrange

-- Something for ./ui.luau to do once after it has drawn.
function board.frame(s: State, frame: Frame)
	s.versions += 1
	frame.version = s.versions
	table.insert(s.frames, frame)
end

function board.reveal(s: State)
	local card = selected(s)
	if card then
		local before = s.list[s.at - 1]
		board.frame(s, {
			op = "reveal",
			id = card.id,
			column = if not before or before.column ~= card.column then card.column else nil,
			top = s.at == 1,
		})
	end
end

local reveal = board.reveal

local function pick(s: State, at: number)
	s.at = math.clamp(at, 1, math.max(1, #s.list))
	local card = selected(s)
	s.sel = if card then card.id else nil
	s.inside, s.item = false, 1
	reveal(s)
end

-- ── what arrives from the server ───────────────────────────────────────────

-- The popup is drawn from nothing: with the last cards, until `got`.
function board.opened(s: State)
	s.sent, s.tried, s.frames = nothing_sent(), nothing_sent(), {}
	s.old, s.lost = s.loaded, nil
	reveal(s)
end

function board.closed(s: State)
	s.typing, s.help, s.pending, s.note = false, false, nil, nil
end

function board.got(s: State, now: any)
	s.cards, s.errors, s.stopped = now.cards, now.errors, now.stopped
	s.paused, s.workers, s.lists = now.paused, now.workers, now.lists
	s.pausing = s.pausing and not s.paused
	for _, card in s.cards do
		local move = s.moving[card.id]
		if move and (move.done or card.column ~= move.from) then
			s.moving[card.id] = nil
		elseif move then
			card.column = move.to
		end
	end
	s.loaded, s.old, s.lost = true, false, nil
	arrange(s)
	if not s.inside then
		reveal(s)
	end
end

function board.lose(s: State, why: string)
	s.lost, s.old = why, false
end

-- Another card is open, or none.
function board.follow(s: State, id: string?)
	s.live = if id then { id = id, lines = {} } else nil
end

function board.said(s: State, entries: { any })
	local live = s.live :: Live
	s.sent.live = nil
	for _, entry in entries do
		if entry.who then
			s.versions += 1
			table.insert(live.lines, { n = s.versions, who = entry.who, text = entry.text })
			if #live.lines > LINES then
				table.remove(live.lines, 1)
			end
		else
			live.head, live.lost = entry, nil
			if entry.new then
				live.lines = {}
			end
		end
	end
end

function board.unheard(s: State, why: string)
	local live = s.live :: Live
	live.lost, s.sent.live = why, nil
end

-- ── the keys ───────────────────────────────────────────────────────────────

local function seek(s: State, by: number, test: (Card) -> boolean)
	for i = 1, #s.list do
		local at = (s.at - 1 + by * i) % #s.list + 1
		if test(s.list[at]) then
			pick(s, at)
			return
		end
	end
	s.note = "Nothing found"
end

local function next_column(s: State, by: number)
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
	pick(s, firsts[math.clamp(now + by, 1, #firsts)])
end

-- Inside a card: from question to question, or the text itself when there are none.
local function step(s: State, by: number, half_page: boolean)
	local card = selected(s)
	if not s.inside then
		pick(s, s.at + by * (if half_page then HALF_PAGE else 1))
	elseif card and #card.items > 0 and not half_page then
		s.item = math.clamp(s.item + by, 1, #card.items)
		board.frame(s, { op = "item", at = s.item })
	else
		board.frame(s, { op = "scroll", what = "card", by = by, page = half_page })
	end
end

local KEYS: { [string]: (s: State) -> () } = {
	j = function(s)
		step(s, 1, false)
	end,
	k = function(s)
		step(s, -1, false)
	end,
	["ctrl+d"] = function(s)
		step(s, 1, true)
	end,
	["ctrl+u"] = function(s)
		step(s, -1, true)
	end,
	["}"] = function(s)
		next_column(s, 1)
	end,
	["{"] = function(s)
		next_column(s, -1)
	end,
	gg = function(s)
		pick(s, 1)
	end,
	G = function(s)
		pick(s, #s.list)
	end,
	l = function(s)
		s.inside = selected(s) ~= nil
	end,
	h = function(s)
		s.inside, s.problem = false, nil
		reveal(s)
	end,
	J = function(s)
		board.frame(s, { op = "scroll", what = "live", by = 1, page = true })
	end,
	K = function(s)
		board.frame(s, { op = "scroll", what = "live", by = -1, page = true })
	end,
	["]r"] = function(s)
		seek(s, 1, red)
	end,
	["[r"] = function(s)
		seek(s, -1, red)
	end,
	n = function(s)
		seek(s, 1, function(card)
			return hit(s, card)
		end)
	end,
	N = function(s)
		seek(s, -1, function(card)
			return hit(s, card)
		end)
	end,
	["/"] = function(s)
		s.typing, s.query = true, ""
		arrange(s)
	end,
	r = function(s)
		local card = selected(s)
		s.repo = if s.repo == nil and card then card.repo else nil
		arrange(s)
		reveal(s)
	end,
	["."] = function(s)
		s.show_hidden = not s.show_hidden
		arrange(s)
		reveal(s)
	end,
	["?"] = function(s)
		s.help = true
		reveal(s) -- the help takes room from the list
	end,
}
local PREFIX = { g = true, ["]"] = true, ["["] = true, ["alt+w"] = true }

local SAME = { down = "j", up = "k", right = "l", enter = "l", left = "h" }

local HELP = {
	{ "j k", "next, previous card" },
	{ "{ }", "previous, next column" },
	{ "gg G", "first, last card" },
	{ "ctrl+d ctrl+u", "half a page down, up" },
	{ "l Enter", "into the card" },
	{ "h", "out of the card" },
	{ "J K", "down, up in what its worker does" },
	{ "]r [r", "next, previous card that needs you" },
	{ "/", "search the titles" },
	{ "n N", "next, previous match" },
	{ "r", "only this project, or all" },
	{ ".", "show or hide Closed and Dropped" },
	{ "Space", "what you can do with the card" },
	{ "o", "new idea" },
	{ "u", "undo the last move" },
	{ "!", "stop every worker, or let them go on" },
	{ "+ -", "more, fewer workers" },
	{ "Esc", "close the board" },
	{ "?", "all keys" },
}

-- True when the key closes the popup.
function board.press(s: State, key: string): boolean
	s.note = nil
	if s.pending == "alt+w" and key == "b" then -- a popup keeps all keys, also those of base/tern.nix that open it
		return true
	end
	if s.help then
		s.help = false
		return false
	end
	local pressed = (s.pending or "") .. (SAME[key] or key)
	s.pending = nil
	if PREFIX[pressed] then
		s.pending = pressed
	elseif KEYS[pressed] then
		KEYS[pressed](s)
	end
	return false
end

-- ── the search ─────────────────────────────────────────────────────────────

function board.search(s: State, query: string)
	s.query = query
	arrange(s)
end

function board.searched(s: State)
	s.typing = false
	local card = selected(s)
	if s.query ~= "" and not (card and hit(s, card)) then
		KEYS.n(s)
	end
end

-- ── the mouse ──────────────────────────────────────────────────────────────

-- A click on the selected card opens it.
function board.pick(s: State, id: string)
	s.note, s.help = nil, false
	for i, card in s.list do
		if card.id == id then
			if i == s.at then
				s.inside = true
			else
				pick(s, i)
			end
		end
	end
end

function board.pick_item(s: State, item: number)
	s.note, s.help = nil, false
	s.inside, s.item = true, item
end

function board.pick_repo(s: State, repo: string)
	s.note = nil
	s.repo = if repo ~= "" then repo else nil
	arrange(s)
	reveal(s)
end

-- ── what is drawn ──────────────────────────────────────────────────────────

local WAITS = { memory = ", waiting for memory", place = ", waiting for a free place" }

local function auto_text(auto: any): string
	local last = auto.steps[#auto.steps] or ""
	local hosts = auto.hosts or {}
	return "auto: " .. last .. (if last == "deploy" and #hosts > 0 then " " .. table.concat(hosts, " ") else "")
end

local function card_model(s: State, card: Card): any
	local sub = NAME[card.column] .. "  ·  " .. card.repo
	if card.pr then
		sub ..= "  ·  pull request " .. card.pr.number
	end
	if card.auto then
		sub ..= "  ·  " .. auto_text(card.auto)
	end
	sub ..= "  ·  profile " .. card.profile.name
	local items, tasks, comments = {}, {}, {}
	for _, item in card.items do
		local text, skip = board.reply(s, item)
		table.insert(items, {
			from = item.from or "",
			says = item.says or "",
			verdict = item.verdict,
			answer = text,
			skip = skip,
		})
	end
	for _, task in card.tasks do
		table.insert(tasks, { state = task.state, title = task.title })
	end
	for _, comment in card.comments do
		table.insert(comments, { who = comment.who, when = string.sub(comment.when or "", 1, 10) })
	end
	local agent = card.agent
	return {
		id = card.id,
		title = card.title,
		sub = sub,
		red = card.red,
		wait = card.wait,
		review = card.review,
		agent = agent and agent.name .. (if agent.state then "  " .. agent.state else ""),
		desc = (card.desc or "") ~= "",
		items = items,
		tasks = tasks,
		comments = comments,
	}
end

local function banner(s: State): { string }
	local lines = {}
	if s.lost then
		local old = if s.loaded then "Not connected, these cards may be old. " else "Not connected. "
		table.insert(lines, old .. "Trying again. " .. s.lost)
	end
	for _, e in s.errors do
		local what = if e.list then "The list " .. e.list .. " cannot be read: " else "The lists cannot be read: "
		table.insert(lines, what .. e.error)
	end
	for _, profile in s.stopped do
		table.insert(lines, "The dispatcher " .. profile .. " is stopped, no work starts")
	end
	return lines
end

-- key, what it does; a click presses the key
local function hints(s: State): { { string } }
	local card = selected(s)
	if s.help then
		return { { "?", "? close" } }
	elseif s.inside then
		local first = if card and #card.items > 0 then "j k question" else "j k scroll"
		return {
			{ "", first },
			{ "", "ctrl+d ctrl+u page" },
			{ "h", "h back" },
			{ "space", "Space actions" },
			{ "?", "? all keys" },
		}
	end
	return {
		{ "space", "Space actions" },
		{ "l", "l open" },
		{ "o", "o new idea" },
		{ "u", "u undo" },
		{ "/", "/ search" },
		{ "", "]r next red" },
		{ "r", "r project" },
		{ "!", if s.paused or s.pausing then "! go on" else "! stop all" },
		{ "?", "? all keys" },
	}
end

-- The Markdown of the open card and its worker, which Tern draws itself. A name may not move to another node.
local function leaves(card: Card?, live: Live?): any
	local out = {}
	local function add(token: string, text: string)
		out[token] = { kind = "markdown", text = text }
	end
	if card then
		if (card.desc or "") ~= "" then
			add("desc " .. card.id, card.desc)
		end
		for i, comment in card.comments do
			add(i .. " " .. card.id, comment.text)
		end
	end
	for _, line in if live then live.lines else {} do
		if line.who ~= "tool" and line.who ~= "you" then
			add("line " .. line.n, line.text)
		end
	end
	return out
end

-- What ./ui.luau draws. `rows`, `cols`, `card` and `live` are left out while the bundle has them.
function board.model(s: State): any
	local sent = s.sent
	local card, live = selected(s), s.live
	local workers = s.workers
	local out: any = {
		nativeLeaves = leaves(card, live),
		sel = if card then card.id else nil,
		inside = s.inside,
		item = s.item,
		loaded = s.loaded,
		old = s.old,
		paused = s.paused ~= nil or s.pausing,
		banner = banner(s),
		repo = s.repo,
		repos = s.repos,
		need = s.need,
		query = s.query,
		typing = s.typing,
		note = s.note,
		problem = s.problem,
		help = if s.help then HELP else nil,
		hints = hints(s),
		frames = s.frames,
	}
	if workers then
		local limit = s.limit or workers.limit
		out.workers = `{workers.running} of {limit} {if limit == 1 then "worker" else "workers"}`
			.. (WAITS[workers.waits or ""] or "")
		out.starved = workers.waits == "memory"
	end
	s.versions += 1
	local tried: Sent = { version = s.versions, rows = sent.rows, cols = s.cols, card = card, live = live }
	out.version, s.tried = tried.version, tried
	if sent.cols ~= s.cols then
		out.cols, out.rows, tried.rows = s.cols, {}, {}
		for _, other in s.list do
			local row = s.rows[other.id]
			tried.rows[other.id] = row.version
			if sent.rows[other.id] ~= row.version then
				out.rows[other.id] = row.row
			end
		end
	end
	if card and sent.card ~= card then
		out.card = card_model(s, card)
	end
	if live and sent.live ~= live then
		out.live = { id = live.id, head = live.head, lines = live.lines, lost = live.lost }
	end
	return out
end

-- The bundle has drawn the model with this version.
function board.drawn(s: State, version: number)
	if s.tried.version == version then
		s.sent = s.tried
	end
	while s.frames[1] and s.frames[1].version <= version do
		table.remove(s.frames, 1)
	end
end

return board
