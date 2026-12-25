--!strict
-- The board holds no rules: it shows what `dispatch watch` prints, one JSON object per line and change, and calls
-- `dispatch` for everything the user does. Panes are opened by the window half, ./window.luau.
local programs = require("./dispatch")
local dispatch = programs.dispatch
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

-- the key of a column in the menu of moves
local LETTER = {
	todo = "t",
	mine = "m",
	planning = "l",
	planned = "e",
	open = "o",
	in_progress = "i",
	blocked = "b",
	deferred = "f",
	in_review = "v",
	closed = "c",
	dropped = "d",
}

local RETRY_MS = 5000
local ANSWER_MS = programs.answer_ms -- how long a command may take
local CHORD_MS = 200 -- after the last machine
local FOLLOW_MS = 200 -- how long a card must be open before its worker is followed
local LINES = 200 -- of a worker that are shown
local NARROW = 100 -- columns of text; below this the open card is shown under its row
local HALF_PAGE = 6 -- cards

type Card = { [string]: any }
-- What takes the keys instead of the cards: a menu, a question or a text. `id`: the card it is about.
type Mode = { kind: string, id: string?, [string]: any }
type Draft = { text: string?, skip: boolean }
-- A move that is shown before `dispatch` did it.
type Move = { from: string, to: string, done: boolean, undo: boolean }
-- What the worker of the open card does, from `dispatch follow`.
type Live = {
	id: string,
	child: Child?,
	timer: TimerHandle?, -- the start, or the next try
	head: any?, -- the worker, its state and what it has not read yet
	lines: { Node },
	count: number, -- of all lines, for their keys
	lost: string?, -- why the lines are old
}
type State = {
	cards: { Card },
	errors: { any },
	stopped: { string },
	paused: string?,
	pausing: boolean, -- asked for, and `dispatch watch` does not say it yet
	workers: { running: number, limit: number, most: number, waits: string? }?,
	limit: number?, -- the number of workers asked for, until `dispatch workers` answered
	setting: boolean, -- `dispatch workers` runs
	lists: { { name: string, repo: string } },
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
	mode: Mode?,
	note: string?,
	problem: string?, -- why the last command failed

	presses: number,
	moving: { [string]: Move },
	moved: { string }, -- for undo, the last one at the end
	drafts: { [string]: Draft }, -- changed answers, by question
	texts: { [string]: string }, -- texts that could not be sent
	sending: { [string]: boolean }, -- cards whose answers are on their way
	live: Live?,
	follow: string?, -- select this card as soon as it is in the list
}

-- What `ui.el` makes. The functions of `ui` copy all children on every level: 30 ms a key with 200 cards.
local function el(class: string, key: string, children: { Node }, props: { [string]: any }?): Node
	local p: { [string]: any } = props or {}
	p.tag, p.class, p.key = "div", class, key
	return { k = "el", p = p, c = children } :: any
end

-- The list and the open card scroll on their own, so the bar and its warnings stay on top. `height`: at most this part
-- of what it is in.
local function scroller(key: string, children: { Node }, height: number?): Node
	return { k = "scroll", p = { key = key, max = { h = height or 1 } }, c = children } :: any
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

local function card_of(s: State, id: string?): Card?
	for _, card in s.cards do
		if card.id == id then
			return card
		end
	end
	return nil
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
	local known: { [string]: boolean } = {}
	local columns: { [string]: { Card } } = {} -- a card that is being moved is not in its place
	for _, card in s.cards do
		known[card.id] = true
		if s.repo == nil or card.repo == s.repo then
			s.count[card.column] = (s.count[card.column] or 0) + 1
			if card.red then
				s.need += 1
			end
			if s.show_hidden or not HIDDEN[card.column] then
				local column = columns[card.column] or {}
				columns[card.column] = column
				table.insert(column, card)
			end
		end
	end
	for _, column in COLUMNS do
		for _, card in columns[column[1]] or ({} :: { Card }) do
			table.insert(s.list, card)
			if card.id == s.follow then
				s.sel, s.follow = s.follow, nil
			end
			if card.id == s.sel then
				found = #s.list
			end
		end
	end
	if s.mode and s.mode.id and not known[s.mode.id] and s.mode.kind ~= "ask" then
		s.mode = nil
	end
	if not found then
		s.inside, s.item = false, 1
	end
	s.at = found or math.clamp(s.at, 1, math.max(1, #s.list))
	local card = selected(s)
	s.sel = if card then card.id else s.sel
	s.item = math.clamp(s.item, 1, if card then math.max(1, #card.items) else 1)
end

local function narrow(cx: BlockCx): boolean
	return cx.cols < NARROW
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

-- ── the worker of the open card ────────────────────────────────────────────

local function live_line(live: Live, entry: any): Node
	live.count += 1
	local key = "l" .. live.count
	if entry.who == "tool" then
		return el("live-tool", key, { txt("", entry.text) })
	elseif entry.who == "you" then
		return el("live-you", key, { txt("accent", "you"), txt("live-said", entry.text) })
	end
	return el("live-text", key, { ui.md(entry.text) })
end

local function start_follow(s: State, cx: BlockCx, live: Live)
	local said = ""
	local function lose(why: string)
		live.child = nil
		if s.live ~= live then
			return
		end
		live.lost = why
		live.timer = tern.timer(RETRY_MS, function()
			start_follow(s, cx, live)
		end)
		cx:render()
	end
	live.timer = nil
	local ok, child = pcall(tern.process.spawn, { dispatch, "follow", live.id }, {
		stdout = function(line: string)
			local read, entry = pcall(tern.json.decode, line)
			if s.live ~= live or not read or type(entry) ~= "table" then
				return
			end
			if entry.who then
				table.insert(live.lines, live_line(live, entry))
				if #live.lines > LINES then
					table.remove(live.lines, 1)
				end
			else
				live.head, live.lost = entry, nil
				if entry.new then
					live.lines = {}
				end
			end
			cx:render()
		end,
		stderr = function(line: string)
			if line ~= "" then
				said = line
			end
		end,
		exit = function()
			lose(if said == "" then "`dispatch follow` ended" else said)
		end,
	})
	if ok then
		live.child = child
	else
		lose(tostring(child))
	end
end

local function stop_follow(s: State)
	local live = s.live
	s.live = nil
	if live and live.timer then
		live.timer:cancel()
	end
	if live and live.child then
		live.child:kill()
	end
end

-- Follows the card that is open and no other. Called after everything that may open another one.
local function follow_open(s: State, cx: BlockCx)
	local card = if s.inside or not narrow(cx) then selected(s) else nil
	local id = if card then card.id else nil
	if (if s.live then s.live.id else nil) == id then
		return
	end
	stop_follow(s)
	if id then
		local live: Live = { id = id, lines = {}, count = 0 }
		s.live = live
		live.timer = tern.timer(FOLLOW_MS, function()
			start_follow(s, cx, live)
		end)
	end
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
			s.paused, s.workers, s.lists = board.paused, board.workers, board.lists
			s.pausing = s.pausing and not s.paused
			for _, card in s.cards do
				local move = s.moving[card.id]
				if move and (move.done or card.column ~= move.from) then
					s.moving[card.id] = nil
				elseif move then
					card.column = move.to
				end
			end
			s.loaded, s.lost = true, nil
			arrange(s)
			cx:render()
			if not s.inside then
				reveal(s, cx)
			end
			follow_open(s, cx)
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

-- ── commands ───────────────────────────────────────────────────────────────

-- Calls `dispatch`. Some commands do their work and then fail to tell a dispatcher: those have printed something, and
-- only their warning is shown. `failed` may return true when it dealt with the reason itself.
local function run(
	s: State,
	cx: BlockCx,
	args: { string },
	stdin: string?,
	done: ((out: string) -> ())?,
	failed: ((why: string, refused: boolean) -> boolean?)?
)
	local function finish(status: number, out: string, err: string)
		if s.closed then
			return
		end
		local refused = string.find(err, "^dispatch: ") ~= nil or string.find(err, "\ndispatch: ") ~= nil
		local why = "It failed without saying why"
		for line in string.gmatch(err, "[^\r\n]+") do
			why = string.gsub(line, "^dispatch: ", "")
		end
		if status == 0 or string.find(out, "%S") then
			if done then
				done(out)
			end
			if status ~= 0 then
				s.problem = why
			elseif refused then
				s.note = why
			end
		elseif not (failed and failed(why, refused)) then
			s.problem = why
		end
		cx:render()
	end
	s.problem = nil
	local argv = { dispatch }
	table.move(args, 1, #args, 2, argv)
	local ok, why = pcall(
		tern.process.run :: any,
		argv,
		{ stdin = stdin or "", timeout_ms = ANSWER_MS },
		function(result)
			if result.timed_out then
				finish(-1, "", `No answer for {ANSWER_MS // 1000} seconds. Look whether it worked before you try again`)
			else
				finish(result.status, result.stdout, result.stderr)
			end
		end
	)
	if not ok then
		finish(-1, "", tostring(why))
	end
end

local function focus(cx: BlockCx, id: string?)
	cx:render()
	cx:frame({ { "focus", (id or tern.json.null) :: any } })
end

local function set_mode(s: State, cx: BlockCx, mode: Mode?)
	local typed = s.mode and (s.mode.kind == "ask" or s.mode.kind == "list")
	s.mode = mode
	if mode and (mode.kind == "ask" or mode.kind == "list") then
		focus(cx, "dock.mode.field")
		reveal(s, cx) -- the field takes room from the list
	elseif typed then
		focus(cx, nil)
	end
end

-- Opens a field for a text. When `send` fails, `key` brings the text back.
local function ask(s: State, cx: BlockCx, mode: Mode)
	mode.kind = "ask"
	mode.text = s.texts[mode.key] or mode.text or ""
	mode.at = #mode.text -- the caret, in bytes
	set_mode(s, cx, mode)
end

-- For a command that could not send the text of `mode`: opens the field again unless the user went on with something else.
local function keep(s: State, cx: BlockCx, mode: Mode, presses: number, again: string)
	s.texts[mode.key] = mode.text
	if s.presses == presses and not s.mode then
		ask(s, cx, mode)
	else
		s.note = "Your text is kept, " .. again .. " opens it"
	end
end

local function undo(s: State, cx: BlockCx)
	local id = table.remove(s.moved)
	if not id then
		s.note = "Nothing to undo"
		return
	end
	local move = s.moving[id]
	if move and not move.done then
		move.undo = true
		s.note = "Undoing it"
		return
	end
	run(s, cx, { "undo", id }, nil, function()
		s.follow = id
		arrange(s)
		reveal(s, cx)
		s.note = "Undone"
	end, function(_, refused)
		if not refused then -- the server was not reached
			table.insert(s.moved, id)
		end
		return false
	end)
end

local function move_to(s: State, cx: BlockCx, id: string, to: string, reason: Mode?)
	local card = card_of(s, id)
	if not card then
		return
	end
	if s.moving[id] and not s.moving[id].done then
		s.note = "Still moving this card"
		return
	end
	-- a move that is not offered is still tried: `dispatch` says why not
	local move: Move = { from = card.column, to = to, done = false, undo = false }
	for _, offered in card.moves do
		if offered.to == to then
			s.moving[id] = move
			card.column = to
		end
	end
	table.insert(s.moved, id)
	arrange(s)
	reveal(s, cx)
	local presses = s.presses
	run(s, cx, { "move", id, to }, reason and reason.text, function()
		move.done = true
		if reason then
			s.texts[reason.key] = nil
		end
		if move.undo then
			table.insert(s.moved, id)
			undo(s, cx)
		else
			s.note = card.title
				.. " is now in "
				.. NAME[to]
				.. (if to == "dropped" and card.pr then ", its pull request closes in 10 seconds" else "")
				.. ".  u undoes it"
		end
	end, function()
		local last = table.find(s.moved, id)
		if last and not move.undo then
			table.remove(s.moved, last)
		end
		s.moving[id] = nil
		local now = card_of(s, id)
		if now and now.column == to then
			now.column = move.from
		end
		if s.presses == presses then
			s.sel = id
		end
		arrange(s)
		reveal(s, cx)
		if reason then
			keep(s, cx, reason, presses, "moving it to Blocked")
		end
		return false
	end)
end

-- A card goes to Blocked only with a reason.
local function start_move(s: State, cx: BlockCx, id: string, to: string)
	local card = card_of(s, id)
	if not card then
		return
	end
	for _, offered in card.moves do
		if to == "blocked" and offered.to == to then
			ask(
				s,
				cx,
				{
					id = id,
					key = "blocked " .. id,
					title = "What holds " .. card.title .. "?",
					send = function(mode: Mode)
						move_to(s, cx, id, to, mode)
					end,
				} :: any
			)
			return
		end
	end
	move_to(s, cx, id, to)
end

local function confirm(s: State, cx: BlockCx, id: string?, text: string, act: () -> ())
	set_mode(s, cx, { kind = "confirm", id = id, text = text, act = act })
end

-- ── questions of a red card ────────────────────────────────────────────────

-- The answer as it would be sent: the suggested one until the user changes it.
local function reply(s: State, item: any): (string, boolean)
	local draft = s.drafts[item.id]
	if draft then
		return draft.text or "", draft.skip
	end
	return item.answer or "", item.skip == true
end

-- Sends the answers of a card one after the other, then does `after`.
local function send_answers(s: State, cx: BlockCx, card: Card, after: () -> ())
	local left = {}
	for _, item in card.items do
		if item.open or s.drafts[item.id] then
			local text, skip = reply(s, item)
			table.insert(left, { id = item.id, text = text, skip = skip })
		end
	end
	s.sending[card.id] = true
	local function next_one()
		local item = table.remove(left, 1)
		if not item then
			s.sending[card.id] = nil
			after()
			return
		end
		local args = { "answer", item.id }
		if item.skip then
			table.insert(args, "--skip")
		end
		run(s, cx, args, if item.skip then nil else item.text, function()
			s.drafts[item.id] = nil
			next_one()
		end, function()
			s.sending[card.id] = nil
			return false
		end)
	end
	next_one()
end

-- Space g: the answers, then what the user's go means for this card.
local function go(s: State, cx: BlockCx, card: Card)
	if s.sending[card.id] then
		s.note = "Its answers are on their way"
		return
	end
	for i, item in card.items do
		local text, skip = reply(s, item)
		if item.open and not skip and not string.find(text, "%S") then
			s.inside, s.item = true, i
			s.note = "This question has no answer yet: i writes one, x skips it"
			return
		end
	end
	if card.go then
		local asked = card.go
		confirm(s, cx, card.id, asked, function()
			send_answers(s, cx, card, function()
				run(s, cx, { "go", card.id, "--yes", asked }, nil, function(out)
					s.note = string.match(out, "[^\r\n]+")
				end)
			end)
		end)
		return
	end
	local answers = #card.items
	send_answers(s, cx, card, function()
		if card.column == "planned" then
			move_to(s, cx, card.id, "open")
		else
			s.note = "Sent " .. plural(answers, "answer")
		end
	end)
end

local function answer_field(s: State, cx: BlockCx)
	local card = selected(s)
	local item = card and card.items[s.item]
	if not card or not item then
		s.note = "This card has no question"
		return
	end
	ask(
		s,
		cx,
		{
			id = card.id,
			key = "answer " .. item.id,
			title = item.says,
			text = (reply(s, item)),
			send = function(mode: Mode)
				s.drafts[item.id] = { text = mode.text, skip = false }
				s.note = "Space g sends it"
			end,
		} :: any
	)
end

local function skip_question(s: State)
	local card = selected(s)
	local item = card and card.items[s.item]
	if item then
		local text, skip = reply(s, item)
		s.drafts[item.id] = { text = text, skip = not skip }
	end
end

-- ── what can be done with the selected card (Space) ────────────────────────

type Action = {
	key: string,
	name: string | (card: Card) -> string,
	can: (card: Card) -> boolean,
	run: (s: State, cx: BlockCx, card: Card) -> (),
}

local function has_pr(card: Card): boolean
	return card.pr ~= nil
end

local function can_move(card: Card, to: string): boolean
	for _, move in card.moves do
		if move.to == to then
			return true
		end
	end
	return false
end

-- Lets the user tick machines; on Enter or 200 ms after the last letter `done` gets them.
local function choose_machines(
	s: State,
	cx: BlockCx,
	card: Card,
	title: string,
	on: { string },
	done: (hosts: { string }) -> ()
)
	local ticked = {}
	for _, host in on do
		ticked[host] = true
	end
	set_mode(
		s,
		cx,
		{ kind = "machines", id = card.id, title = title, machines = card.machines, on = ticked, done = done }
	)
end

local host = ""
tern.process.run({ "uname", "-n" }, function(result)
	host = string.gsub(result.stdout, "%s", "")
end)

local function together(card: Card): boolean
	return card.agent ~= nil and card.agent.state == "together"
end

-- `pane`: HOST:PANE, where it may already be open.
local function open_pane(cx: BlockCx, what: string, card: Card, pane: string?)
	if pane and string.match(pane, "^[^:]+") == host then
		pane = "here" .. string.sub(pane, #host + 1)
	end
	cx:open("beads-board:" .. what .. "/" .. card.id .. (if pane then "/" .. pane else ""))
end

local ACTIONS: { Action } = {
	{
		key = "g",
		name = function(card)
			local answers = if #card.items > 0 then "Send the answers" else nil
			if card.go and card.starts > 0 then
				return (if answers then answers .. " and start" else "Start") .. " the new tasks"
			elseif card.go then
				return (if answers then answers .. " and approve" else "Approve") .. " the result"
			elseif card.column == "planned" then
				return (if answers then answers .. " and go" else "Go") .. ": a worker may start"
			end
			return answers or ""
		end,
		can = function(card)
			return card.go ~= nil or #card.items > 0 or (card.column == "planned" and can_move(card, "open"))
		end,
		run = go,
	},
	{
		key = "G",
		name = "Merge and deploy to the machines you choose",
		can = function(card)
			return card.column == "in_review" and #card.machines > 0
		end,
		run = function(s, cx, card)
			choose_machines(s, cx, card, "Merge and deploy to", {}, function(hosts)
				local pr = if card.pr then "#" .. card.pr.number else "it"
				local text = "Merge " .. pr .. " and deploy to " .. table.concat(hosts, ", ") .. "?"
				confirm(s, cx, card.id, text, function()
					local args = { "ship", card.id }
					table.move(hosts, 1, #hosts, 3, args)
					table.insert(args, "--yes")
					run(s, cx, args, nil, function(out)
						s.note = string.match(out, "[^\r\n]+")
					end)
				end)
			end)
		end,
	},
	{
		key = "m",
		name = "Move it",
		can = function(card)
			return #card.moves > 0
		end,
		run = function(s, cx, card)
			if narrow(cx) then
				s.inside = false -- the menu is under the card in the list
			end
			set_mode(s, cx, { kind = "move", id = card.id })
			cx:render()
			cx:frame({ { "reveal", "main.app.body.cols.all." .. card.column .. ".rows.moves", "nearest" } })
		end,
	},
	{
		key = "c",
		name = "Comment, its worker reads it too",
		can = function()
			return true
		end,
		run = function(s, cx, card)
			ask(
				s,
				cx,
				{
					id = card.id,
					key = "comment " .. card.id,
					title = "Comment on " .. card.title,
					send = function(mode: Mode)
						local presses = s.presses
						run(s, cx, { "comment", card.id }, mode.text, function()
							s.texts[mode.key] = nil
							s.note = "Comment kept on the card"
						end, function()
							keep(s, cx, mode, presses, "Space c")
							return false
						end)
					end,
				} :: any
			)
		end,
	},
	{
		key = "e",
		name = "Edit the description in nvim",
		can = function()
			return true
		end,
		run = function(_, cx, card)
			open_pane(cx, "edit", card)
		end,
	},
	{
		key = "d",
		name = "Drop it",
		can = function(card)
			return can_move(card, "dropped")
		end,
		run = function(s, cx, card)
			move_to(s, cx, card.id, "dropped")
		end,
	},
	{
		key = "a",
		name = "Auto: how far it goes without you",
		can = function(card)
			return #card.steps > 0
		end,
		run = function(s, cx, card)
			local on = {}
			for _, step in if card.auto then card.auto.steps else {} do
				on[step] = true
			end
			set_mode(s, cx, { kind = "auto", id = card.id, on = on, touched = false })
		end,
	},
	{
		key = "p",
		name = "Profile of omp",
		can = function(card)
			return #card.profiles > 0
		end,
		run = function(s, cx, card)
			local rows = { { name = "", label = "As the project", on = not card.profile.override } }
			for _, name in card.profiles do
				table.insert(
					rows,
					{ name = name, label = name, on = card.profile.override and card.profile.name == name }
				)
			end
			set_mode(s, cx, {
				kind = "list",
				id = card.id,
				title = "Profile of omp for " .. card.title,
				hint = if card.agent and card.agent.state == "running"
					then "A worker runs: this counts from the next start"
					else nil,
				placeholder = "Type to filter",
				text = "",
				at = 0,
				at_row = 1,
				rows = function()
					return rows
				end,
				pick = function(row: any)
					set_mode(s, cx, nil)
					run(s, cx, { "profile", card.id, if row.name == "" then "--clear" else row.name }, nil, function()
						s.note = "Profile: " .. row.label
					end)
				end,
			})
		end,
	},
	{
		key = "l",
		name = "Labels",
		can = function()
			return true
		end,
		run = function(s, cx, card)
			set_mode(s, cx, {
				kind = "list",
				id = card.id,
				title = "Labels of " .. card.title,
				placeholder = "Type to filter, or a new label",
				text = "",
				at = 0,
				at_row = 1,
				new = true,
				rows = function()
					local now = card_of(s, card.id)
					local on, rows = {}, {}
					for _, tag in if now then now.tags else {} do
						on[tag] = true
					end
					local seen = {}
					for _, other in s.cards do
						for _, tag in other.tags do
							if not seen[tag] then
								seen[tag] = true
								table.insert(rows, { name = tag, label = tag, on = on[tag] == true })
							end
						end
					end
					table.sort(rows, function(a, b)
						return a.name < b.name
					end)
					return rows
				end,
				pick = function(row: any)
					run(s, cx, { "tag", card.id, (if row.on then "-" else "+") .. row.name }, nil, function(out)
						local now = card_of(s, card.id)
						if now then
							now.tags = {}
							for tag in string.gmatch(out, "[^\r\n]+") do
								table.insert(now.tags, tag)
							end
						end
					end)
				end,
			})
		end,
	},
	{
		key = "o",
		name = function(card)
			return if card.column == "planning" then "Go to its planner" else "Plan it with a planner"
		end,
		can = function(card)
			return card.column == "todo" or card.column == "planning" or card.column == "in_review"
		end,
		run = function(s, cx, card)
			run(s, cx, { "plan", card.id, "-", "--check" }, nil, function()
				open_pane(cx, "plan", card)
			end, function(why)
				-- refused because a planner is in that pane
				if card.planner_pane and string.find(why, card.planner_pane, 1, true) then
					open_pane(cx, "planner", card, card.planner_pane)
					return true
				end
				return false
			end)
		end,
	},
	{
		key = "w",
		name = function(card)
			return if together(card) then "Go on working on it together" else "Work on it together with a worker"
		end,
		can = function(card)
			return card.column == "in_review" or together(card)
		end,
		run = function(_, cx, card)
			open_pane(cx, "pair", card, if together(card) then card.pair_pane else nil)
		end,
	},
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

local function act(s: State, cx: BlockCx, card: Card, key: string)
	for _, action in ACTIONS do
		if action.key == key and action.can(card) then
			action.run(s, cx, card)
		end
	end
end

-- ── what is not about a card ───────────────────────────────────────────────

local here = "" -- the folder of the pane the user came from

-- ── what ./link.luau of any window asks ────────────────────────────────────

local HOLD_MS = 8000 -- until an answer without lines, so that a window notices when none come
local UNASKED_MS = 60000

type Line = { at: number, text: string, head: boolean }
type Waiting = { ev: any, seen: number, timer: TimerHandle? }
-- One child of `dispatch` for all who ask for the same.
type Feed = { lines: { Line }, waiting: { Waiting }, child: Child?, unasked: TimerHandle? }

local feeds: { [string]: Feed } = {}
local count = os.time() * 1000 -- of all lines; also grows from one run of this plugin to the next

local function reply_to(feed: Feed, waiting: Waiting, even_none: boolean)
	local texts = {}
	for _, line in feed.lines do
		if line.at > waiting.seen then
			table.insert(texts, line.text)
		end
	end
	if #texts > 0 or even_none then
		table.remove(feed.waiting, table.find(feed.waiting, waiting))
		if waiting.timer then
			waiting.timer:cancel()
		end
		waiting.ev:reply({ seen = count, lines = tern.json.array(texts) })
	end
end

-- Keeps what a window that asks for the first time needs: the last board, or of a worker the entries since `new`.
local function keep_line(feed: Feed, text: string, all: boolean)
	local read, entry = pcall(tern.json.decode, text)
	if not read or type(entry) ~= "table" then
		return
	end
	local lines = feed.lines
	local head = entry.who == nil
	if not all or entry.new then
		table.clear(lines)
	end
	-- the first line stays, as it says `new`; of the other heads only the last one counts
	for i = 2, #lines do
		if lines[i].head == head and (head or #lines > LINES) then
			table.remove(lines, i)
			break
		end
	end
	count += 1
	table.insert(lines, { at = count, text = text, head = head })
end

local function end_feed(key: string, feed: Feed)
	feeds[key] = nil
	if feed.unasked then
		feed.unasked:cancel()
	end
	if feed.child then
		feed.child:kill()
	end
end

local function start_feed(key: string, args: { string }): Feed
	local feed: Feed = { lines = {}, waiting = {} }
	feeds[key] = feed
	local said = ""
	local function lose(why: string)
		if feeds[key] == feed then
			feed.child = nil
			end_feed(key, feed)
		end
		for _, waiting in feed.waiting do
			if waiting.timer then
				waiting.timer:cancel()
			end
			waiting.ev:reply({ error = why })
		end
		feed.waiting = {}
	end
	local ok, child = pcall(tern.process.spawn, { dispatch, table.unpack(args) }, {
		stdout = function(text: string)
			keep_line(feed, text, args[1] == "follow")
			for _, waiting in table.clone(feed.waiting) do
				reply_to(feed, waiting, false)
			end
		end,
		stderr = function(line: string)
			if line ~= "" then
				said = line
			end
		end,
		exit = function()
			lose(if said == "" then `\`dispatch {args[1]}\` ended` else said)
		end,
	})
	if ok then
		feed.child = child
	else
		tern.timer(0, function() -- after the one who asks is waiting
			lose(tostring(child))
		end)
	end
	return feed
end

local function listen(ev: any, args: { string })
	local key = table.concat(args, " ")
	local feed = feeds[key] or start_feed(key, args)
	if feed.unasked then
		feed.unasked:cancel()
	end
	feed.unasked = tern.timer(UNASKED_MS, function()
		end_feed(key, feed)
	end)
	-- a number from a run that got further than this one says nothing about these lines
	local waiting: Waiting = { ev = ev, seen = if ev.data.seen > count then 0 else ev.data.seen }
	table.insert(feed.waiting, waiting)
	waiting.timer = tern.timer(HOLD_MS, function()
		reply_to(feed, waiting, true)
	end)
	reply_to(feed, waiting, false)
end

local function run_for(ev: any)
	local ok, why = pcall(
		tern.process.run :: any,
		{ dispatch, table.unpack(ev.data.args) },
		{ stdin = ev.data.stdin or "", timeout_ms = ANSWER_MS },
		function(result)
			if not result.timed_out then -- else the window has stopped waiting too
				ev:reply({ status = result.status, stdout = result.stdout, stderr = result.stderr })
			end
		end
	)
	if not ok then
		ev:reply({ status = -1, stdout = "", stderr = tostring(why) })
	end
end

tern.on("message", function(ev)
	local data = ev.data
	if data.op == "run" then
		run_for(ev)
	elseif data.op == "watch" then
		listen(ev, { "watch" })
	elseif data.op == "follow" then
		listen(ev, { "follow", data.card })
	else
		here = data.here
		return true
	end
	return nil
end)

tern.on("unload", function()
	for key, feed in feeds do
		end_feed(key, feed)
	end
end)

-- The list a new idea goes on: that of the pane he came from, a checkout or a worktree of the project.
local function list_here(s: State): number
	local function at(repo: string?): number?
		for i, list in s.lists do
			if list.repo == repo then
				return i
			end
		end
		return nil
	end
	local found: number? = nil
	for part in string.gmatch(here, "[^/]+") do
		found = at(part) or found
	end
	local card = selected(s)
	return found or at(s.repo) or at(card and card.repo) or 1
end

local function new_idea(s: State, cx: BlockCx)
	if #s.lists == 0 then
		s.note = "The lists are not read yet"
		return
	end
	ask(
		s,
		cx,
		{
			key = "todo",
			title = "New idea, the first line is its title",
			list = s.lists[list_here(s)].name,
			send = function(mode: Mode)
				local presses = s.presses
				run(s, cx, { "todo", mode.list }, mode.text, function(out)
					s.texts[mode.key] = nil
					s.follow = string.match(out, "%S+")
					arrange(s) -- it may be here already
					reveal(s, cx)
					s.note = "Added to " .. mode.list
				end, function()
					keep(s, cx, mode, presses, "o")
					return false
				end)
			end,
		} :: any
	)
end

-- The kill switch.
local function pause(s: State, cx: BlockCx)
	if s.paused or s.pausing then
		confirm(s, cx, nil, "Let the workers go on?", function()
			run(s, cx, { "resume" }, nil, function()
				s.paused, s.pausing = nil, false
				s.note = "The workers go on"
			end)
		end)
		return
	end
	s.pausing = true
	run(s, cx, { "pause" }, nil, function(out)
		if s.pausing then
			s.paused, s.pausing = out, false
		end
	end, function()
		s.pausing = false
		return false
	end)
end

-- One command at a time, so that quick presses can't arrive in another order.
local function set_workers(s: State, cx: BlockCx, limit: number)
	s.setting = true
	run(s, cx, { "workers", tostring(limit) }, nil, function()
		s.setting = false
		if s.workers then
			s.workers.limit = limit
		end
		if s.limit and s.limit ~= limit then
			set_workers(s, cx, s.limit)
		else
			s.limit = nil
		end
	end, function()
		s.setting, s.limit = false, nil
		return false
	end)
end

local function change_workers(s: State, cx: BlockCx, by: number)
	if not s.workers then
		s.note = "The number of workers is not read yet"
		return
	end
	local now = s.limit or s.workers.limit
	local limit = math.clamp(now + by, 1, s.workers.most)
	if limit == now then
		s.note = if by > 0 then `At most {limit} workers` else "At least 1 worker, ! stops all"
		return
	end
	s.limit = limit
	if not s.setting then
		set_workers(s, cx, limit)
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

local LIVE = "main.app.body.panel.live.log"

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
	J = function(_, cx)
		cx:frame({ { "scroll", LIVE, "page-down" } })
	end,
	K = function(_, cx)
		cx:frame({ { "scroll", LIVE, "page-up" } })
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
		s.mode = { kind = "help" }
		reveal(s, cx)
	end,
	[" "] = function(s, cx)
		s.mode = if s.sel and selected(s) then { kind = "card", id = s.sel } else nil
		reveal(s, cx)
	end,
	o = new_idea,
	u = undo,
	["+"] = function(s, cx)
		change_workers(s, cx, 1)
	end,
	["-"] = function(s, cx)
		change_workers(s, cx, -1)
	end,
	i = function(s, cx)
		if s.inside then
			answer_field(s, cx)
		end
	end,
	x = function(s)
		if s.inside then
			skip_question(s)
		end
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
	{ "J K", "down, up in what its worker does" },
	{ "]r [r", "next, previous card that needs you" },
	{ "/", "search the titles" },
	{ "n N", "next, previous match" },
	{ "r", "only this project, or all" },
	{ ".", "show or hide Closed and Dropped" },
	{ "Space", "what you can do with the card" },
	{ "i", "inside: write the answer" },
	{ "x", "inside: skip the question, or not" },
	{ "o", "new idea" },
	{ "u", "undo the last move" },
	{ "!", "stop every worker, or let them go on" },
	{
		"+ -",
		"let one more worker run, or one less. A feature's tasks run one after another unless marked parallel, so more workers help when several features run",
	},
	{ "?", "all keys" },
}

-- ── the view ───────────────────────────────────────────────────────────────

local function auto_text(auto: any): string
	local last = auto.steps[#auto.steps] or ""
	local hosts = auto.hosts or {}
	return "auto: " .. last .. (if last == "deploy" and #hosts > 0 then " " .. table.concat(hosts, " ") else "")
end

local function labels(card: Card): { Node }
	local out = { txt("tag", card.repo) }
	for _, tag in card.tags do
		table.insert(out, txt("tag", tag))
	end
	if card.auto then
		table.insert(out, txt("tag", "auto: " .. (card.auto.steps[#card.auto.steps] or "")))
	end
	if card.profile.override then
		table.insert(out, txt("tag", "profile " .. card.profile.name))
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
	if card.review then
		table.insert(out, txt("tag", card.review))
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
	return el(
		class,
		key_of(card.id),
		parts,
		{ actions = { click = "pick=" .. card.id }, drop = "drop-" .. card.column }
	)
end

-- What its worker does, under the open card; nil when it never had one.
local function live_node(s: State, card: Card): Node?
	local live = s.live
	local head = live and live.id == card.id and live.head
	if not live or not head or not head.worker then
		return nil
	end
	local parts = {
		el("live-head", "head", {
			txt(if head.state == "finished" then "dim" else "live", "● " .. head.worker),
			txt("dim", head.state or ""),
		}),
		{
			k = "scroll",
			p = { key = "log", stick = "end", noun = "line", max = { h = 1 } },
			c = live.lines,
		} :: any,
	}
	if live.lost then
		table.insert(parts, el("wait", "lost", { txt("", "Not connected, trying again. " .. live.lost) }))
	end
	for i, text in head.waiting do
		table.insert(
			parts,
			el("live-you", "w" .. i, {
				txt("accent", "you"),
				txt("live-said", text),
				txt("wait", "waits for the worker to wake"),
			})
		)
	end
	if head.state ~= "finished" then
		table.insert(
			parts,
			el("live-write", "write", { txt("", "Write to the worker"), txt("menu-key", "Space c") }, {
				actions = { click = "write" },
			})
		)
	end
	return el("live-box", "live", parts)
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
	sub ..= "  ·  profile " .. card.profile.name
	local parts = { el("panel-title", "title", { txt("", card.title) }), el("dim", "sub", { txt("", sub) }) }
	local function add(class: string, key: string, text: string?)
		if text and text ~= "" then
			table.insert(parts, el(class, key, { txt("", text) }))
		end
	end
	add("redtext", "red", card.red)
	add("wait", "wait", card.wait)
	if card.review then
		table.insert(parts, el("meta", "review", { txt("tag", card.review) }))
	end
	local live = live_node(s, card)
	if card.agent and not live then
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
		local text, skip = reply(s, item)
		if skip or text ~= "" then
			table.insert(lines, el("item-answer", "answer", { txt("", if skip then "Skipped" else text) }))
		end
		table.insert(
			parts,
			el(
				"item" .. (if on then " on" else "") .. (if skip then " skip" else ""),
				"it" .. i,
				lines,
				{ actions = { click = "item=" .. i } }
			)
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
		"panel" .. (if s.inside then " inside" else "") .. (if live then " with-live" else ""),
		"panel",
		{ scroller(key_of(card.id), { el("parts", "parts", parts) }, if live then 0.5 else 1), live }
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

local WAITS = { memory = ", waiting for memory", place = ", waiting for a free place" }

local function workers_node(workers: any, limit: number?): Node
	local function button(text: string, by: string): Node
		return ui.el("button", { key = by, class = "tab", text = text, actions = { click = "workers=" .. by } })
	end
	local most = limit or workers.limit
	local text = `{workers.running} of {most} {if most == 1 then "worker" else "workers"}`
	return el("workers", "workers", {
		txt(if workers.waits == "memory" then "wait" else "", text .. (WAITS[workers.waits or ""] or "")),
		button("-", "-1"),
		button("+", "1"),
	})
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
	local status = {}
	if s.workers then
		table.insert(status, workers_node(s.workers, s.limit))
	end
	if s.loaded then
		local class = if s.need > 0 then "need redtext" else "need dim"
		table.insert(status, txt(class, if s.need == 1 then "1 needs you" else s.need .. " need you"))
	end
	return el("bar", "bar", { el("tabs", "tabs", tabs), el("status", "status", status) })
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
				{ actions = if clickable and row[1] ~= "" then { click = "key=" .. row[1] } else nil }
			)
		)
	end
	return el(class, "mode", { txt("strong", title), el("menu-rows", "rows", out) })
end

-- ── the modes: each has a view for the dock and takes the keys ─────────────

type Kind = {
	hint: { { string } }, -- key, what it does; also buttons
	view: (s: State, mode: Mode) -> Node?,
	key: (s: State, cx: BlockCx, mode: Mode, key: Key, pressed: string) -> (),
}

-- The caret of a field is counted in UTF-16 units, here it is in bytes.
local function utf16(text: string): number
	local n = 0
	for _, code in utf8.codes(text) do
		n += if code > 0xFFFF then 2 else 1
	end
	return n
end

local function field(mode: Mode, kind: string): Node
	return {
		k = kind,
		p = {
			key = "field",
			text = mode.text,
			cursor = utf16(string.sub(mode.text, 1, mode.at)),
			placeholder = mode.placeholder,
			maxLines = if kind == "editor" then 8 else nil,
		},
	} :: any
end

local function step_back(text: string, at: number): number
	return if at > 0 then (utf8.offset(text, -1, at + 1) or 1) - 1 else 0
end

local function step_on(text: string, at: number): number
	return if at < #text then (utf8.offset(text, 2, at + 1) or #text + 1) - 1 else at
end

-- Moves the caret by a line and keeps its column.
local function other_line(text: string, at: number, by: number): number
	local starts = { 0 }
	for place in string.gmatch(text, "()\n") do
		table.insert(starts, place :: any)
	end
	local line = 1
	while starts[line + 1] and starts[line + 1] <= at do
		line += 1
	end
	local goal = starts[line + by]
	if not goal then
		return if by < 0 then 0 else #text
	end
	local wanted = utf8.len(string.sub(text, starts[line] + 1, at)) or 0
	local last = (starts[line + by + 1] or #text + 1) - 1
	for _ = 1, wanted do
		goal = if goal < last then step_on(text, goal) else goal
	end
	return goal
end

-- Typing in the field of a mode. True when the key was for the text.
local function edit(mode: Mode, key: Key, lines: boolean): boolean
	local text, at, name = mode.text, mode.at, key.name
	local from, to, new = at, at, ""
	if name == "left" then
		mode.at = step_back(text, at)
	elseif name == "right" then
		mode.at = step_on(text, at)
	elseif lines and (name == "up" or name == "down") then
		mode.at = other_line(text, at, if name == "up" then -1 else 1)
	elseif name == "home" or name == "end" then
		local left = string.match(string.sub(text, 1, at), "[^\n]*$") or ""
		local right = string.match(text, "^[^\n]*", at + 1) or ""
		mode.at = if name == "home" then at - #left else at + #right
	elseif name == "backspace" and (key.ctrl or key.alt or key.meta) or name == "w" and (key.ctrl or key.meta) then
		from = at - #(string.match(string.sub(text, 1, at), "[^%s]*%s*$") or "")
	elseif name == "backspace" then
		from = step_back(text, at)
	elseif name == "delete" then
		to = step_on(text, at)
	elseif lines and name == "enter" and key.shift then
		new = "\n"
	elseif
		key.text
		and name ~= "enter"
		and name ~= "tab"
		and name ~= "escape"
		and not (key.ctrl or key.alt or key.meta)
	then
		new = string.gsub(string.gsub(key.text, "\r\n?", "\n"), if lines then "[%c]" else "%c", function(c)
			return if lines and (c == "\n" or c == "\t") then c else ""
		end)
	else
		return false
	end
	if from ~= to or new ~= "" then
		mode.text = string.sub(text, 1, from) .. new .. string.sub(text, to + 1)
		mode.at = from + #new
	end
	return true
end

local function list_rows(mode: Mode): { any }
	local query = string.match(mode.text, "^%s*(.-)%s*$") or ""
	local rows, same = {}, false
	for _, row in mode.rows() do
		if string.find(string.lower(row.label), string.lower(query), 1, true) then
			table.insert(rows, row)
		end
		same = same or row.name == query
	end
	if mode.new and query ~= "" and not same then
		table.insert(rows, { name = query, label = "New label: " .. query, on = false })
	end
	return rows
end

local STEP_NAME = {
	approve = "Approve: start as soon as its plan is ready",
	merge = "Merge: when the agent review is good",
	deploy = "Deploy: to the machines you choose",
	off = "Off: here it can only be turned off, as a whole",
}

local MODES: { [string]: Kind } = {
	help = {
		hint = { { "escape", "Esc close" } },
		view = function()
			return menu("menu help", "All keys", HELP, false)
		end,
		key = function(s, cx)
			set_mode(s, cx, nil)
		end,
	},
	card = {
		hint = { { "escape", "Esc close" } },
		view = function(s, mode)
			local card = card_of(s, mode.id)
			local rows = {}
			for _, action in ACTIONS do
				if card and action.can(card) then
					local name = action.name
					table.insert(rows, { action.key, if type(name) == "function" then name(card) else name })
				end
			end
			return menu("menu", if card then card.title else "", rows, true)
		end,
		key = function(s, cx, mode, _, pressed)
			set_mode(s, cx, nil)
			local card = card_of(s, mode.id)
			if card then
				act(s, cx, card, pressed)
			end
		end,
	},
	-- shown under the card, see `view`
	move = {
		hint = { { "escape", "Esc close" } },
		view = function()
			return nil
		end,
		key = function(s, cx, mode, _, pressed)
			set_mode(s, cx, nil)
			local card = card_of(s, mode.id)
			for _, move in if card then card.moves else {} do
				if LETTER[move.to] == pressed then
					start_move(s, cx, mode.id :: string, move.to)
				end
			end
		end,
	},
	confirm = {
		hint = { { "enter", "Enter yes" }, { "escape", "Esc no" } },
		view = function(_, mode)
			return el("menu", "mode", { txt("strong", mode.text) })
		end,
		key = function(s, cx, mode, key)
			if key.name == "escape" then
				set_mode(s, cx, nil)
			elseif key.name == "enter" then
				set_mode(s, cx, nil)
				mode.act()
			end
		end,
	},
	machines = {
		hint = { { "enter", "Enter go on" }, { "escape", "Esc stop" } },
		view = function(_, mode)
			local rows = {}
			for _, name in mode.machines do
				local mark = if mode.on[name] then "☑ " else "☐ "
				table.insert(rows, { string.sub(name, 1, 1), mark .. name })
			end
			table.insert(rows, { "a", "all" })
			return menu("menu", mode.title, rows, true)
		end,
		key = function(s, cx, mode, key, pressed)
			local all, letter = true, pressed == "a"
			for _, name in mode.machines do
				all = all and mode.on[name] == true
				letter = letter or pressed == string.sub(name, 1, 1)
			end
			if not letter and key.name ~= "enter" and key.name ~= "escape" then
				return
			end
			if mode.timer then
				mode.timer:cancel()
				mode.timer = nil
			end
			if key.name == "escape" then
				set_mode(s, cx, nil)
				return
			end
			for _, name in mode.machines do
				if pressed == "a" then
					mode.on[name] = not all
				elseif pressed == string.sub(name, 1, 1) then
					mode.on[name] = not mode.on[name]
				end
			end
			local hosts = {}
			for _, name in mode.machines do
				if mode.on[name] then
					table.insert(hosts, name)
				end
			end
			if #hosts > 0 and key.name == "enter" then
				mode.done(hosts)
			elseif #hosts > 0 then
				mode.timer = tern.timer(CHORD_MS, function()
					if s.mode == mode and not s.closed then
						mode.done(hosts)
						cx:render()
					end
				end)
			end
		end,
	},
	auto = {
		hint = { { "enter", "Enter save" }, { "escape", "Esc leave" } },
		view = function(s, mode)
			local rows = {}
			local card = card_of(s, mode.id)
			local steps = if card then card.steps else {}
			if card and card.auto and steps[1] == "off" then
				for _, step in card.auto.steps do
					table.insert(rows, { "", (if mode.on.off then "☐ " else "☑ ") .. STEP_NAME[step] })
				end
			end
			for _, step in steps do
				table.insert(
					rows,
					{ string.sub(step, 1, 1), (if mode.on[step] then "☑ " else "☐ ") .. STEP_NAME[step] }
				)
			end
			return menu("menu wide", "Without you, this card may", rows, true)
		end,
		key = function(s, cx, mode, key, pressed)
			if key.name == "escape" then
				set_mode(s, cx, nil)
				return
			end
			local card = card_of(s, mode.id)
			if key.name ~= "enter" or not card then
				local steps = if card then card.steps else {}
				for at, step in steps do
					if string.sub(step, 1, 1) == pressed then
						local on = not mode.on[step]
						mode.touched = true
						for i, other in steps do
							if (on and i <= at) or (not on and i >= at) then
								mode.on[other] = on
							end
						end
					end
				end
				return
			end
			if not mode.touched or (card.steps[1] == "off" and not mode.on.off) then
				set_mode(s, cx, nil)
				return
			end
			local last = "off"
			for _, step in card.steps do
				last = if mode.on[step] then step else last
			end
			local function save(hosts: { string })
				local args = { "auto", card.id, last }
				table.move(hosts, 1, #hosts, 4, args)
				run(s, cx, args, nil, function()
					s.note = "auto: " .. last .. (if #hosts > 0 then " to " .. table.concat(hosts, ", ") else "")
				end)
			end
			set_mode(s, cx, nil)
			if last == "deploy" then
				local before = if card.auto then card.auto.hosts else {}
				choose_machines(s, cx, card, "Deploy it to", before, function(hosts)
					local text = "Merge it and deploy it to "
						.. table.concat(hosts, ", ")
						.. " without asking you again?"
					confirm(s, cx, card.id, text, function()
						save(hosts)
					end)
				end)
			else
				save({})
			end
		end,
	},
	list = {
		hint = { { "enter", "Enter choose" }, { "escape", "Esc close" } },
		view = function(_, mode)
			local parts = { txt("strong", mode.title) }
			if mode.hint then
				table.insert(parts, txt("wait", mode.hint))
			end
			table.insert(parts, field(mode, "input"))
			local rows = {}
			for i, row in list_rows(mode) do
				table.insert(
					rows,
					el(
						"menu-row choice" .. (if i == mode.at_row then " on" else ""),
						"r" .. i,
						{ txt("menu-key", if row.on then "✓" else ""), txt("", row.label) },
						{ actions = { click = "row=" .. i } }
					)
				)
			end
			table.insert(parts, el("choices", "rows", rows))
			return el("menu", "mode", parts)
		end,
		key = function(s, cx, mode, key)
			local rows = list_rows(mode)
			if key.name == "escape" then
				set_mode(s, cx, nil)
			elseif key.name == "up" or key.name == "down" then
				mode.at_row = math.clamp(mode.at_row + (if key.name == "down" then 1 else -1), 1, math.max(1, #rows))
			elseif key.name == "enter" then
				local row = rows[mode.at_row]
				if row then
					mode.text, mode.at, mode.at_row = "", 0, 1
					mode.pick(row)
				end
			elseif edit(mode, key, false) then
				mode.at_row = 1
			end
		end,
	},
	ask = {
		hint = { { "enter", "Enter or ctrl+s save" }, { "escape", "Esc leave" } },
		view = function(_, mode)
			local parts = { txt("strong title", mode.title) }
			if mode.list then
				table.insert(
					parts,
					el("project", "list", { txt("accent", "Project: " .. mode.list), txt("dim", "Tab changes it") }, {
						actions = { click = "key=tab" },
					})
				)
			end
			table.insert(parts, field(mode, "editor"))
			return el("menu", "mode", parts)
		end,
		key = function(s, cx, mode, key)
			local save = key.name == "enter" and not key.shift or key.name == "s" and (key.ctrl or key.meta)
			if key.name == "escape" then
				s.texts[mode.key] = nil
				set_mode(s, cx, nil)
			elseif save then
				if string.find(mode.text, "%S") then
					set_mode(s, cx, nil)
					mode.send(mode)
				end
			elseif key.name == "tab" and mode.list then
				for i, list in s.lists do
					if list.name == mode.list then
						mode.list = s.lists[(i - 1 + (if key.shift then -1 else 1)) % #s.lists + 1].name
						break
					end
				end
			else
				edit(mode, key, true)
			end
		end,
	},
}

local function dock(s: State): Node
	local out = {}
	local card = selected(s)
	local mode = s.mode
	if s.problem then
		table.insert(out, el("problem redtext", "problem", { txt("", s.problem) }))
	end
	if mode then
		local node = MODES[mode.kind].view(s, mode)
		if node then
			table.insert(out, node)
		end
	end
	-- key, what it does; a click presses the key
	local hints: { { string } }
	if mode then
		hints = MODES[mode.kind].hint
	elseif s.inside then
		hints = { { "h", "h back" }, { "space", "Space actions" }, { "?", "? all keys" } }
		if card and #card.items > 0 then
			hints = { { "j", "j k question" }, { "i", "i answer" }, { "x", "x skip" }, table.unpack(hints) }
		else
			hints = { { "j", "j k scroll" }, { "", "ctrl+d ctrl+u page" }, table.unpack(hints) }
		end
	else
		hints = {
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
	local foot = {}
	if s.lost and s.loaded then
		table.insert(foot, txt("wait", "Not connected"))
	end
	if s.typing then
		table.insert(foot, txt("accent", "/" .. s.query .. "▏"))
		table.insert(foot, txt("dim", "Enter first match   Esc leave"))
	elseif s.note and not mode then
		table.insert(foot, txt("accent", s.note))
	else
		for i, hint in hints do
			local actions = if hint[1] ~= "" then { click = "key=" .. hint[1] } else nil
			table.insert(foot, el("hint", "h" .. i, { txt("", hint[2]) }, { actions = actions }))
		end
	end
	table.insert(out, el("foot", "foot", foot))
	return ui.col(out)
end

-- The moves of a card, shown right under it.
local function moves_node(card: Card): Node
	local rows = {}
	for _, move in card.moves do
		table.insert(
			rows,
			el(
				"move",
				move.to,
				{ txt("strong", NAME[move.to]), txt("dim why", move.why), txt("move-key", LETTER[move.to]) },
				{ actions = { click = "key=" .. LETTER[move.to] } }
			)
		)
	end
	return el("moves", "moves", rows)
end

local function view(s: State, cx: BlockCx): BlockView
	local rows: { [string]: { Node } } = {}
	local card = selected(s)
	local below = narrow(cx)
	for _, other in s.list do
		local column = rows[other.column] or {}
		rows[other.column] = column
		table.insert(column, card_node(s, other))
		if s.mode and s.mode.kind == "move" and s.mode.id == other.id then
			table.insert(column, moves_node(other))
		end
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
				{ el("sec-head", "head", head), el("rows", "rows", rows[id] or {}, { drag = "reorder" }) },
				{ drop = "drop-" .. id }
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
	if s.paused or s.pausing then
		table.insert(
			app,
			1,
			el("paused", "paused", { txt("", "Paused, ! to go on") }, { actions = { click = "key=!" } })
		)
	end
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

local function press(s: State, cx: BlockCx, key: Key): boolean
	s.presses += 1
	if s.typing then
		typed(s, cx, key)
		return true
	end
	local mode = s.mode
	local writes = mode ~= nil and (mode.kind == "ask" or mode.kind == "list")
	local held = key.ctrl or key.alt or key.meta
	-- Tern gives Ctrl of a PC keyboard as `meta` in some windows
	if not mode and (key.ctrl or key.meta) and (key.name == "d" or key.name == "u") then
		step(s, cx, if key.name == "d" then 1 else -1, true)
		return true
	end
	if held and not writes then
		return false
	end
	s.note = nil
	-- in a menu the letters are its own: Enter and the arrows must not become one of them
	local pressed = (if mode then nil else SAME[key.name]) or key.text or key.name
	if pressed == "!" and not writes then
		set_mode(s, cx, nil)
		pause(s, cx)
		return true
	end
	if mode then
		MODES[mode.kind].key(s, cx, mode, key, pressed)
		return true
	end
	if key.name == "escape" then
		s.pending, s.problem = nil, nil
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
	local does = KEYS[pressed]
	if does then
		does(s, cx)
	end
	return true
end

local function clicked(s: State, ev: UiEvent, cx: BlockCx)
	if ev.ev ~= "action" then
		return
	end
	s.note = nil
	s.presses += 1
	local to = string.match(ev.act or "", "^drop%-(.+)$")
	if to then
		local key = string.match(ev.item or "", "[^%.]+$")
		for _, card in s.cards do
			if key_of(card.id) == key then
				set_mode(s, cx, nil)
				s.sel, s.inside = card.id, false
				arrange(s)
				start_move(s, cx, card.id, to)
				return
			end
		end
	elseif ev.act == "workers" then
		change_workers(s, cx, tonumber(ev.value) or 0)
	elseif ev.act == "pick" then
		set_mode(s, cx, nil)
		for i, card in s.list do
			if card.id == ev.value then
				if i == s.at then
					s.inside = true
				else
					pick(s, cx, i)
				end
			end
		end
	elseif ev.act == "item" then
		set_mode(s, cx, nil)
		s.inside, s.item = true, tonumber(ev.value) or 1
	elseif ev.act == "row" and s.mode and s.mode.kind == "list" then
		s.mode.at_row = tonumber(ev.value) or 1
		press(s, cx, { name = "enter", ctrl = false, alt = false, shift = false, meta = false })
	elseif ev.act == "write" then
		local card = selected(s)
		if card then
			act(s, cx, card, "c")
		end
	elseif ev.act == "repo" then
		s.repo = if ev.value ~= "" then ev.value else nil
		arrange(s)
		reveal(s, cx)
	elseif ev.act == "key" then
		local name = ev.value
		local text = if #name == 1 then name else nil
		press(s, cx, { name = name, text = text, ctrl = false, alt = false, shift = false, meta = false })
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
			lists = {},
			pausing = false,
			setting = false,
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
			presses = 0,
			moving = {},
			moved = {},
			drafts = {},
			texts = {},
			sending = {},
		}
		watch(s, cx)
		return s
	end,
	unmount = function(s: State)
		s.closed = true
		stop_follow(s)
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
	resize = function(s: State, _, _, cx)
		follow_open(s, cx)
	end,
	event = function(s: State, ev, cx)
		clicked(s, ev, cx)
		follow_open(s, cx)
	end,
	key = function(s: State, key: Key, cx)
		local done = press(s, cx, key)
		follow_open(s, cx)
		return done
	end,
})
