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
local PLACES = 100 -- that ctrl+o and ctrl+i remember

export type Card = { [string]: any }
-- What ./ui.luau scrolls after it has drawn: `reveal` a card, or `scroll` the open card or its worker.
type Frame = { op: string, [string]: any }
type Row = { version: number, same: string, row: any }
-- What the worker or the planner of the open card does, from `dispatch follow`.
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
	run: (
		args: { string },
		stdin: string?,
		done: (status: number, out: string, err: string) -> (),
		slow: boolean? -- it may take minutes
	) -> (),
	after: (ms: number, act: () -> ()) -> () -> (), -- returns what stops it
	draw: () -> (),
	failed: (why: string) -> (),
	open: (what: string, card: string, pane: string?) -> string?,
	url: (url: string) -> (),
	copy: (text: string) -> (),
	-- Tern's own menu and field for one line. `done` is not called when the user leaves without an answer.
	pick: (question: Question, done: (item: any) -> ()) -> (),
	prompt: (question: Question, done: (text: string) -> ()) -> (),
}
-- What `cx:pick` or `cx:prompt` takes.
type Question = { placeholder: string, icon: string, action: string, items: { any }?, value: string? }
-- Where the focus was. `id`: nil when no card was shown.
type Place = { id: string?, repo: string?, show_hidden: boolean, inside: boolean }
-- The field for a comment on a card. `gen` is a new one when the board changes the text itself: the bundle then draws a new
-- field, and what still arrives from the old one is not read.
export type Write = {
	text: string,
	gen: number,
	sending: number, -- how many comments are on their way
	says: string?, -- about the last one
	bad: boolean, -- its worker did not get it
}
-- A project of the user, and what its cards start with. `ending`: what approving a card does, "merge" or "review".
-- `works`: workers take tasks from it.
export type List = { name: string, repo: string, works: boolean, profile: string, ending: string }
-- The project that is being added, or that could not be.
export type Adding = { link: string, profile: string?, running: boolean }
type Sent = { version: number, rows: { [string]: number }, cols: any?, card: Card?, live: Live? }
export type State = {
	does: Does,
	cards: { Card },
	errors: { any },
	stopped: { string },
	limits: { { profile: string, text: string } },
	paused: string?,
	pausing: boolean, -- asked for, and `dispatch watch` does not say it yet
	workers: { running: number, limit: number, most: number, waits: string? }?,
	limit: number?, -- the number of workers asked for, until `dispatch workers` answered
	setting: boolean, -- `dispatch workers` runs
	lists: { List },
	profiles: { string }, -- of omp, that a project may be set to
	here: string, -- the folder of the pane under the popup
	loaded: boolean,
	old: boolean, -- the cards are from before the popup was opened
	lost: string?, -- why the cards are old

	repo: string?, -- nil: all
	show_hidden: boolean,
	-- made from the fields above by `arrange`
	list: { Card },
	at: number, -- place of the selected card in `list`
	cols: { any },
	rows: { [string]: Row },
	repos: { string },
	need: number,
	arranged: number, -- how often

	sel: string?,
	inside: boolean,
	item: number,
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
	texts: { [string]: { string } }, -- texts that were not sent, by the key of their mode; the last one opens first
	writes: { [string]: Write }, -- by card
	reasons: { [string]: string }, -- why a card is blocked, when that was not sent, by card
	sending: { [string]: boolean }, -- cards whose answers are on their way
	follow: string?, -- select this card as soon as it is in the list
	adding: Adding?,
	added: string?, -- show this project as soon as the server has told of it
	visit: string?, -- open this card as soon as the server has told its cards
	places: { Place }, -- for ctrl+o and ctrl+i, the newest at the end
	place: number, -- where these keys are in `places`; behind its end after a jump
	focus: number, -- grows when the bundle must take the focus back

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
		limits = {},
		pausing = false,
		setting = false,
		lists = {},
		profiles = {},
		here = "",
		loaded = false,
		old = false,
		show_hidden = false,
		list = {},
		at = 1,
		cols = {},
		rows = {},
		repos = {},
		need = 0,
		arranged = 0,
		inside = false,
		item = 1,
		help = false,
		presses = 0,
		moving = {},
		moved = {},
		drafts = {},
		texts = {},
		writes = {},
		reasons = {},
		sending = {},
		places = {},
		place = 1,
		focus = 0,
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

local function red(card: Card): boolean
	return card.red ~= nil
end

-- ── the rows of the list ───────────────────────────────────────────────────

-- `text` in pieces; the title of a card in `waits_for` has the id of that card.
type Piece = { text: string, id: string? }
local function pieces(text: string, waits_for: { { id: string, title: string } }): { Piece }
	local out: { Piece } = {}
	local used: { [string]: boolean } = {}
	-- both texts of `dispatch cards` that name these cards have "waits for" before them
	local _, from = string.find(string.lower(text), "waits for ", 1, true)
	local at = 1
	while from do
		local first, last, id
		for _, card in waits_for do
			local a, b = string.find(text, card.title, from, true)
			if a and not used[card.id] and (not first or a < first or (a == first and b > last)) then
				first, last, id = a, b, card.id
			end
		end
		if not first then
			break
		end
		if first > at then
			table.insert(out, { text = string.sub(text, at, first - 1) })
		end
		table.insert(out, { text = string.sub(text, first, last), id = id })
		used[id] = true
		at = last + 1
		from = at
	end
	if at <= #text then
		table.insert(out, { text = string.sub(text, at) })
	end
	return out
end

-- Its transcript is shown then, and Enter goes to it.
function board.planner_here(card: Card): boolean
	return card.planner ~= nil and (card.planner.state == "working" or card.planner.state == "waiting")
end

-- What the planner of a card in planning does; of one on another host only that host is known.
local function planner_text(card: Card): string?
	local planner = card.planner
	if not planner then
		return nil
	elseif planner.state == "working" then
		return "planner working"
	elseif planner.state == "waiting" then
		return "planner waits for you"
	end
	return "planner on " .. planner.host
end

-- The other cards of the planner of `card`, as links.
local function also_plans(s: State, card: Card): { Piece }?
	local out: { Piece } = {}
	for _, other in if card.planner then s.cards else {} do
		if other.planner and other.id ~= card.id and other.planner_pane == card.planner_pane then
			table.insert(out, { text = if #out == 0 then "also plans " else ", " })
			table.insert(out, { text = other.title, id = other.id })
		end
	end
	return if #out > 0 then out else nil
end

type Tag = { text: string, class: string, pieces: { Piece }? }
local function tags_of(card: Card): { Tag }
	local out: { Tag } = { { text = card.repo, class = "" } }
	local function add(text: string, class: string?, parts: { Piece }?)
		table.insert(out, { text = text, class = class or "", pieces = parts })
	end
	for _, tag in card.tags do
		add(tag)
	end
	local planner = planner_text(card)
	if planner then
		add(planner, if card.planner.state == "waiting" then "asks" else nil)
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
		add(card.wait, "waits", if #card.waits_for > 0 then pieces(card.wait, card.waits_for) else nil)
	end
	if card.review then
		add(card.review)
	end
	return out
end

-- Keeps the row, and its version, of a card that looks the same.
local function row_of(s: State, card: Card, was: Row?): Row
	local tags = tags_of(card)
	local tone = if card.red then "red" elseif card.wait then "yellow" else ""
	local agent = if card.agent then { name = card.agent.name, active = card.agent.active } else nil
	local parts = { card.title, tone, if agent then agent.name else "", tostring(agent and agent.active) }
	for _, tag in tags do
		table.insert(parts, tag.text)
		table.insert(parts, tag.class)
	end
	for _, other in card.waits_for do
		table.insert(parts, other.id)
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
	s.arranged += 1
	s.sent.card = nil -- it may have changed in place
	local wanted = board.card_of(s, s.follow)
	if s.mode and s.mode.kind == "write" then
		s.follow = nil -- the card he writes on stays open
	elseif wanted and (s.show_hidden or not HIDDEN[wanted.column]) then
		s.sel, s.follow, s.inside, s.item = wanted.id, nil, false, 1
		s.repo = if s.repo then wanted.repo else nil
	end
	for _, card in s.cards do
		if not repos[card.repo] then
			repos[card.repo] = true
			table.insert(s.repos, card.repo)
		end
	end
	for _, list in s.lists do
		if list.works and not repos[list.repo] then -- a project without cards
			repos[list.repo] = true
			table.insert(s.repos, list.repo)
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
	s.help, s.pending, s.note, s.visit = false, nil, nil, nil
end

function board.got(s: State, now: any)
	s.cards, s.errors = now.cards, now.errors
	s.stopped, s.limits = now.stopped, now.limits
	s.paused, s.workers, s.lists = now.paused, now.workers, now.lists
	s.profiles = now.profiles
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
	if s.visit then
		board.visit(s, s.visit)
	end
	if s.added then
		board.show_project(s, s.added)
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

local function here(s: State): Place
	local card = selected(s)
	return { id = if card then card.id else nil, repo = s.repo, show_hidden = s.show_hidden, inside = s.inside }
end

-- An open card is the same place as the closed one.
local function same_place(a: Place, b: Place): boolean
	return a.id == b.id and a.repo == b.repo and a.show_hidden == b.show_hidden
end

-- Adds a place at the end, or puts it over the last one when that is the same.
local function remember(s: State, place: Place)
	local last = s.places[#s.places]
	if last and same_place(last, place) then
		s.places[#s.places] = place
		return
	end
	table.insert(s.places, place)
	if #s.places > PLACES then
		table.remove(s.places, 1)
	end
end

-- Does what moves the focus further than one step, so that ctrl+o comes back.
local function leap(s: State, move: () -> ())
	local from = here(s)
	move()
	if same_place(from, here(s)) and (from.inside or not s.inside) then
		return
	end
	for at = #s.places, s.place + 1, -1 do
		s.places[at] = nil
	end
	remember(s, from)
	s.place = #s.places + 1
end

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

-- Shows a card wherever it is; an open card stays open and is this one then.
function board.show(s: State, id: string): boolean
	local card = board.card_of(s, id)
	if not card then
		return false
	end
	if s.repo and s.repo ~= card.repo then
		s.repo = card.repo
	end
	s.show_hidden = s.show_hidden or HIDDEN[card.column] == true
	s.sel, s.item, s.follow = id, 1, nil
	arrange(s)
	reveal(s)
	return true
end

-- Like `show`, and ctrl+o comes back.
function board.jump(s: State, id: string)
	s.note, s.help = nil, false
	leap(s, function()
		if not board.show(s, id) then
			s.note = "This card is not on the board"
		end
	end)
end

-- Like `jump`, and opens the card. One that is not here yet is waited for until the server has told its cards.
function board.visit(s: State, id: string)
	s.visit = nil
	if not board.card_of(s, id) and (s.old or s.lost or not s.loaded) then
		s.visit = id
		return
	end
	leap(s, function()
		if board.show(s, id) then
			s.inside = true
		else
			s.note = "This card is not on the board"
		end
	end)
end

-- Shows a project that was just added, unless he does something with a card. The server may tell of it only later.
function board.show_project(s: State, name: string)
	s.added = nil
	if s.mode and s.mode.id then
		return
	end
	for _, list in s.lists do
		if list.name == name then
			leap(s, function()
				s.repo = list.repo
				arrange(s)
				reveal(s)
			end)
			return
		end
	end
	s.added = name
end

local function still_there(s: State, place: Place): boolean
	if place.id then
		return board.card_of(s, place.id) ~= nil
	end
	return place.repo == nil or table.find(s.repos, place.repo) ~= nil
end

-- ctrl+o and ctrl+i: to the next place in that direction that is another one and still there.
local function travel(s: State, by: number)
	local now = here(s)
	local at = s.place + by
	while s.places[at] and (same_place(s.places[at], now) or not still_there(s, s.places[at])) do
		at += by
	end
	local to = s.places[at]
	if not to then
		return
	end
	if by < 0 and s.place >= #s.places then
		remember(s, now)
	end
	s.place = table.find(s.places, to) or 1
	s.repo, s.show_hidden, s.inside = to.repo, to.show_hidden, to.inside
	if not (to.id and board.show(s, to.id)) then
		arrange(s)
		reveal(s)
	end
end

local function go_to_blocker(s: State)
	local card = selected(s)
	local others = if card then card.waits_for else {}
	if #others == 0 then
		s.note = "Waits for no other card"
	elseif #others == 1 then
		board.jump(s, others[1].id)
	else
		local items = {}
		for _, other in others do
			table.insert(items, { label = other.title, detail = other.id, id = other.id })
		end
		local question = { placeholder = "The cards it waits for", icon = "link", action = "go to it", items = items }
		s.does.pick(question, function(item)
			board.jump(s, item.id)
		end)
	end
end

-- Every card in Tern's menu, which filters on the label only.
local function search(s: State)
	local columns: { [string]: { Card } } = {}
	for _, column in COLUMNS do
		columns[column[1]] = {}
	end
	for _, shown in { true, false } do
		for _, card in s.cards do
			if (s.repo == nil or card.repo == s.repo) == shown then
				table.insert(columns[card.column], card)
			end
		end
	end
	local items = {}
	for _, column in COLUMNS do
		for _, card in columns[column[1]] do
			local words = { card.title, card.id, card.repo, table.unpack(card.tags) }
			table.insert(items, {
				label = table.concat(words, "  "),
				group = column[2],
				id = card.id,
			})
		end
	end
	if #items == 0 then
		s.note = "No cards yet"
		return
	end
	s.does.pick({ placeholder = "Go to a card", icon = "search", action = "go to it", items = items }, function(item)
		board.jump(s, item.id)
	end)
end

-- Through All and the projects, round and round.
local function next_project(s: State, by: number)
	local at = if s.repo then table.find(s.repos, s.repo) or 0 else 0
	at = (at + by) % (#s.repos + 1)
	s.repo = if at > 0 then s.repos[at] else nil
	arrange(s)
	reveal(s)
end

local function leaps(move: (s: State) -> ()): (s: State) -> ()
	return function(s)
		leap(s, function()
			move(s)
		end)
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
	["}"] = leaps(function(s)
		next_column(s, 1)
	end),
	["{"] = leaps(function(s)
		next_column(s, -1)
	end),
	gg = leaps(function(s)
		pick(s, 1)
	end),
	G = leaps(function(s)
		pick(s, #s.list)
	end),
	l = leaps(function(s)
		s.inside = selected(s) ~= nil
	end),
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
	["]r"] = leaps(function(s)
		seek(s, 1, red)
	end),
	["[r"] = leaps(function(s)
		seek(s, -1, red)
	end),
	["/"] = search,
	gd = go_to_blocker,
	["ctrl+o"] = function(s)
		travel(s, -1)
	end,
	["ctrl+i"] = function(s)
		travel(s, 1)
	end,
	tab = leaps(function(s)
		next_project(s, 1)
	end),
	["shift+tab"] = leaps(function(s)
		next_project(s, -1)
	end),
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
	{ "Enter", "in an open card: to its planner" },
	{ "h", "out of the card" },
	{ "J K", "down, up in what its worker or planner does" },
	{ "]r [r", "next, previous card that needs you" },
	{ "/", "find a card and go to it" },
	{ "gd", "the card it waits for" },
	{ "ctrl+o ctrl+i", "back, forward through your jumps" },
	{ "Tab Shift+Tab", "next, previous project" },
	{ "P", "the project: its profile, its ending, or add one" },
	{ ".", "show or hide Closed and Dropped" },
	{ "Space", "what you can do with the card" },
	{ "o", "new idea, or a card for yourself" },
	{ "tt tm td", "quick task that ends in review, merge, deploy" },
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

-- ── the mouse ──────────────────────────────────────────────────────────────

-- A click on the selected card opens it.
function board.pick(s: State, id: string)
	s.note, s.help = nil, false
	for i, card in s.list do
		if card.id == id then
			leap(s, function()
				if i == s.at then
					s.inside = true
				else
					pick(s, i)
				end
			end)
			return
		end
	end
end

function board.pick_item(s: State, item: number)
	s.note, s.help = nil, false
	leap(s, function()
		s.inside, s.item = true, item
	end)
end

function board.pick_repo(s: State, repo: string)
	s.note = nil
	leap(s, function()
		s.repo = if repo ~= "" then repo else nil
		arrange(s)
		reveal(s)
	end)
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
	local agent, planner = card.agent, planner_text(card)
	return {
		id = card.id,
		title = card.title,
		sub = sub,
		red = card.red and pieces(card.red, card.waits_for),
		wait = card.wait and pieces(card.wait, card.waits_for),
		review = card.review,
		agent = agent and { name = agent.name, active = agent.active },
		planner = planner and { name = planner, active = card.planner.state == "working" },
		also = also_plans(s, card),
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
		{ "tab", "Tab project" },
		{ "P", "P its settings" },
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
		limits = s.limits,
		adding = if s.adding and s.adding.running then `Adding {s.adding.link}, this can take minutes` else nil,
		repo = s.repo,
		show_hidden = s.show_hidden,
		repos = s.repos,
		need = s.need,
		note = s.note,
		problem = s.problem,
		help = if s.help then HELP else nil,
		hints = hints(s),
		frames = s.frames,
		focus = s.focus,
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

-- The model of the list beside a program, with these cards marked. Always whole, as each window that shows it draws it.
function board.beside(s: State, marks: { [string]: boolean }, focus: number): any
	local rows = {}
	for id, row in s.rows do
		rows[id] = row.row
	end
	s.versions += 1
	return {
		beside = true,
		marks = marks,
		sel = s.sel,
		loaded = s.loaded,
		repo = s.repo,
		show_hidden = s.show_hidden,
		banner = banner(s),
		limits = {},
		cols = s.cols,
		rows = rows,
		order = s.arranged,
		focus = focus,
		frames = { s.frames[#s.frames] },
		version = s.versions,
	}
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
