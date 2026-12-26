--!strict
-- All that changes a card, a project or the workers, on top of ./board.luau: the menus, the questions, the texts and the calls of
-- `dispatch`. It knows no rules about cards: `dispatch` says what a card can do.
local board = require("./board")

type State = board.State
type Card = board.Card
type Mode = board.Mode
type Move = board.Move

local NAME = board.NAME
local arrange, card_of, reply, reveal, selected =
	board.arrange, board.card_of, board.reply, board.reveal, board.selected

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
local CHORD_MS = 200 -- after the last machine

local actions = {}

-- ── commands ───────────────────────────────────────────────────────────────

-- Whether a command of `dispatch` did its work, its last line of errors, and whether `dispatch` itself wrote that. Some
-- commands do their work and then fail to tell a dispatcher: those have printed something.
local function outcome(status: number, out: string, err: string): (boolean, string, boolean)
	local why = "It failed without saying why"
	for line in string.gmatch(err, "[^\r\n]+") do
		why = string.gsub(line, "^dispatch: ", "")
	end
	local refused = string.find(err, "^dispatch: ") ~= nil or string.find(err, "\ndispatch: ") ~= nil
	return status == 0 or string.find(out, "%S") ~= nil, why, refused
end

-- Calls `dispatch`. Of a command that did its work only the warning is shown. `failed` may return true when it dealt with the reason itself.
local function run(
	s: State,
	args: { string },
	stdin: string?,
	done: ((out: string) -> ())?,
	failed: ((why: string, refused: boolean) -> boolean?)?,
	slow: boolean?
)
	s.problem = nil
	s.does.run(args, stdin, function(status, out, err)
		local did, why, refused = outcome(status, out, err)
		local problem: string? = nil
		if did then
			if done then
				done(out)
			end
			if status ~= 0 then
				problem = why
			elseif refused then
				s.note = why
			end
		elseif not (failed and failed(why, refused)) then
			problem = why
		end
		if problem then
			s.problem = problem
			s.does.failed(problem)
		end
		s.does.draw()
	end, slow)
end

local function keep_text(s: State, mode: Mode)
	local texts = s.texts[mode.key] or {}
	table.insert(texts, mode.text)
	s.texts[mode.key] = texts
end

-- Says how to open the last text that is kept for `mode`.
local function say_kept(s: State, mode: Mode)
	local card = selected(s)
	local keys = mode.again
	if mode.id and not (card and card.id == mode.id) then
		local other = card_of(s, mode.id)
		if not other then
			s.note = "Your text is kept, but its card is gone"
			return
		end
		keys ..= " on " .. other.title
	end
	local open = s.mode
	local after = if open and open.kind == "ask" and open.key == mode.key then " after this one" else ""
	s.note = `Your text is kept, {keys} opens it{after}`
end

-- `sent`: the text of the sheet that this closes is on its way, so it is not kept.
local function set_mode(s: State, mode: Mode?, sent: boolean?)
	local old = s.mode
	if old and old.kind == "ask" and old ~= mode and not sent then
		if old.text ~= old.first and string.find(old.text, "%S") then
			keep_text(s, old)
		end
	end
	if old and old.stop then
		old.stop()
	end
	s.mode = mode
	if old ~= mode then
		reveal(s) -- the menu takes room from the list, or gives it back
	end
end

-- Opens the sheet for a text; `key` brings back the last one that was not sent, and `again` are the keys that do so.
-- The sheet holds that text until it is closed, so another one that fails meanwhile is kept beside it.
local function ask(s: State, mode: Mode)
	mode.kind = "ask"
	mode.first = mode.first or mode.text or ""
	local texts = s.texts[mode.key]
	mode.text = texts and table.remove(texts) or mode.text or ""
	set_mode(s, mode)
end

-- For a command that could not send the text of `mode`: opens the sheet again unless the user went on with something else.
local function keep(s: State, mode: Mode, presses: number)
	keep_text(s, mode)
	if s.presses == presses and not s.mode then
		ask(s, mode)
	else
		say_kept(s, mode)
	end
end

-- ── the field for a comment ────────────────────────────────────────────────

-- The part of a planner has no field: he writes to it in omp.
local function can_write(card: Card): boolean
	return not board.planner_here(card)
end

local function has_worker(s: State, card: Card): boolean
	local head = if s.live and s.live.id == card.id then s.live.head else nil
	if head then
		return head.worker ~= nil and head.state ~= "finished"
	end
	return card.agent ~= nil
end

local function write_of(s: State, id: string): board.Write
	local write = s.writes[id] or { text = "", gen = 0, sending = 0, bad = false }
	s.writes[id] = write
	return write
end

local function put_text(s: State, write: board.Write, text: string)
	s.versions += 1
	write.text, write.gen = text, s.versions
end

-- The field is free for the next comment at once. One that fails comes back to it, or after the one he writes by then.
local function send_comment(s: State, card: Card)
	local write = write_of(s, card.id)
	local text = write.text
	if not string.find(text, "%S") then
		return
	end
	local key = "comment " .. card.id
	local kept = s.texts[key] or {}
	s.texts[key] = kept
	put_text(s, write, table.remove(kept) or "")
	write.sending += 1
	write.says, write.bad = nil, false
	s.does.run({ "comment", card.id }, text, function(status, out, err)
		local did, why, refused = outcome(status, out, err)
		write.sending -= 1
		if not did then
			if string.find(write.text, "%S") then
				table.insert(kept, text)
			else
				put_text(s, write, text)
			end
		end
		if status ~= 0 or refused then
			write.says, write.bad = why, true
			local open = selected(s)
			if not (open and open.id == card.id) then
				s.note = if did
					then `The comment on {card.title}: {why}`
					else `Your text is kept, Space c on {card.title} opens it`
			end
			s.does.failed(why)
		elseif not write.bad then -- else another one failed meanwhile
			write.says = if has_worker(s, card) then nil else "Kept on the card"
		end
		s.does.draw()
	end)
end

local function write_model(s: State, card: Card): any
	local write = write_of(s, card.id)
	local says = if write.sending > 0 and not write.bad then "Sending" else write.says
	if #(s.texts["comment " .. card.id] or {}) > 0 then
		says = (if says then says .. ". " else "") .. "Another text that was not sent comes back after this one"
	end
	return {
		id = card.id,
		gen = write.gen,
		text = write.text,
		hint = if has_worker(s, card) then "Write to the worker" else "Comment, it is kept on the card",
		says = says,
		bad = write.bad,
	}
end

local function first_line(out: string): string?
	return string.match(out, "[^\r\n]+")
end

local function undo(s: State)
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
	run(s, { "undo", id }, nil, function()
		s.follow = id
		arrange(s)
		reveal(s)
		s.note = "Undone"
	end, function(_, refused)
		if not refused then -- the server was not reached
			table.insert(s.moved, id)
		end
		return false
	end)
end

local ask_reason: (s: State, card: Card) -> ()

local function move_to(s: State, id: string, to: string, reason: string?)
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
	reveal(s)
	local presses = s.presses
	run(s, { "move", id, to }, reason, function()
		move.done = true
		if move.undo then
			undo(s)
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
		reveal(s)
		if reason then
			s.reasons[id] = reason
			if s.presses == presses and now and not s.mode then
				ask_reason(s, now)
			else
				s.note = "Your reason is kept, moving it to Blocked shows it"
			end
		end
		return false
	end)
end

function ask_reason(s: State, card: Card)
	s.does.prompt({
		placeholder = "What holds " .. card.title .. "?",
		icon = "lock",
		action = "move it to Blocked",
		value = s.reasons[card.id],
	}, function(text)
		s.reasons[card.id] = nil
		if string.find(text, "%S") then
			move_to(s, card.id, "blocked", text)
		end
	end)
end

-- A card goes to Blocked only with a reason.
local function start_move(s: State, id: string, to: string)
	local card = card_of(s, id)
	if not card then
		return
	end
	for _, offered in card.moves do
		if to == "blocked" and offered.to == to then
			ask_reason(s, card)
			return
		end
	end
	move_to(s, id, to)
end

local function confirm(s: State, id: string?, text: string, act: () -> ())
	set_mode(s, { kind = "confirm", id = id, text = text, act = act })
end

-- ── the questions of a red card ────────────────────────────────────────────

-- Sends the answers of a card one after the other, then does `after`.
local function send_answers(s: State, card: Card, after: () -> ())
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
		run(s, args, if item.skip then nil else item.text, function()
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
local function go(s: State, card: Card)
	if s.sending[card.id] then
		s.note = "Its answers are on their way"
		return
	end
	for i, item in card.items do
		local text, skip = reply(s, item)
		if item.open and not skip and not string.find(text, "%S") then
			board.pick_item(s, i)
			s.note = "This question has no answer yet: Space a writes one, Space x skips it"
			return
		end
	end
	local asked = card.go
	if asked then
		confirm(s, card.id, asked, function()
			send_answers(s, card, function()
				run(s, { "go", card.id, "--yes", asked }, nil, function(out)
					s.note = first_line(out)
				end)
			end)
		end)
		return
	end
	local answers = #card.items
	send_answers(s, card, function()
		if card.column == "planned" then
			move_to(s, card.id, "open")
		else
			s.note = "Sent " .. board.plural(answers, "answer")
		end
	end)
end

-- ── what can be done with the selected card (Space) ────────────────────────

type Action = {
	key: string,
	name: string | (card: Card) -> string,
	can: (card: Card) -> boolean,
	run: (s: State, card: Card) -> (),
}

local function always(): boolean
	return true
end

local function has_pr(card: Card): boolean
	return card.pr ~= nil
end

local function has_items(card: Card): boolean
	return #card.items > 0
end

local function can_move(card: Card, to: string): boolean
	for _, move in card.moves do
		if move.to == to then
			return true
		end
	end
	return false
end

local function together(card: Card): boolean
	return card.agent ~= nil and card.agent.state == "together"
end

-- Lets the user tick machines; on Enter or 200 ms after the last letter `done` gets them.
local function choose_machines(s: State, card: Card, title: string, on: { string }, done: (hosts: { string }) -> ())
	local ticked = {}
	for _, host in on do
		ticked[host] = true
	end
	set_mode(s, { kind = "machines", id = card.id, title = title, machines = card.machines, on = ticked, done = done })
end

local function open(s: State, what: string, card: Card, pane: string?)
	s.note = s.does.open(what, card.id, pane)
end

local function set_label(s: State, id: string, label: string, on: boolean)
	local function show(on: boolean)
		local card = card_of(s, id)
		if not card then
			return
		end
		local tags = {}
		for _, tag in card.tags do
			if tag ~= label then
				table.insert(tags, tag)
			end
		end
		if on then
			table.insert(tags, label)
		end
		card.tags = tags
		arrange(s)
	end
	show(on) -- the menu is open again before `dispatch` answers
	run(s, { "tag", id, (if on then "+" else "-") .. label }, nil, nil, function()
		show(not on)
		return false
	end)
end

-- `cx:pick` takes one row, so it opens again after each until the user leaves it.
local function choose_labels(s: State, id: string)
	local card = card_of(s, id)
	if not card then
		return
	end
	local items, seen = {}, {}
	for _, other in s.cards do
		for _, label in other.tags do
			if not seen[label] then
				seen[label] = true
				table.insert(items, { label = label, name = label, current = table.find(card.tags, label) ~= nil })
			end
		end
	end
	table.sort(items, function(a, b)
		return a.label < b.label
	end)
	table.insert(items, { label = "New label", icon = "plus", current = false })
	local question = { placeholder = "Labels of " .. card.title, icon = "tag", action = "set or remove", items = items }
	s.does.pick(question, function(item)
		if item.name then
			set_label(s, id, item.name, not item.current)
			choose_labels(s, id)
			return
		end
		s.does.prompt({ placeholder = "New label", icon = "tag", action = "add it" }, function(text)
			local label = string.match(text, "^%s*(.-)%s*$") or ""
			if label ~= "" then
				set_label(s, id, label, true)
			end
			choose_labels(s, id)
		end)
	end)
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
		run = function(s, card)
			choose_machines(s, card, "Merge and deploy to", {}, function(hosts)
				local pr = if card.pr then "#" .. card.pr.number else "it"
				local text = "Merge " .. pr .. " and deploy to " .. table.concat(hosts, ", ") .. "?"
				confirm(s, card.id, text, function()
					local args = { "ship", card.id }
					table.move(hosts, 1, #hosts, 3, args)
					table.insert(args, "--yes")
					run(s, args, nil, function(out)
						s.note = first_line(out)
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
		run = function(s, card)
			set_mode(s, { kind = "move", id = card.id })
			board.frame(s, { op = "moves" })
		end,
	},
	{
		key = "c",
		name = "Comment, its worker reads it too",
		can = can_write,
		run = function(s, card)
			s.inside = true
			set_mode(s, { kind = "write", id = card.id })
		end,
	},
	{
		key = "i",
		name = "Edit the description in nvim",
		can = always,
		run = function(s, card)
			if card.no_edit then
				set_mode(s, { kind = "no_edit", id = card.id, text = card.no_edit })
			else
				open(s, "edit", card)
			end
		end,
	},
	{
		key = "a",
		name = "Answer the question",
		can = has_items,
		run = function(s, card)
			local item = card.items[s.item]
			s.inside = true
			ask(
				s,
				{
					id = card.id,
					key = "answer " .. item.id,
					title = item.says,
					hint = "Your answer",
					icon = "pen",
					action = "keep the answer",
					again = "Space a",
					text = (reply(s, item)),
					send = function(mode: Mode)
						s.drafts[item.id] = { text = mode.text, skip = false }
						arrange(s)
						s.note = "Space g sends it"
					end,
				} :: any
			)
		end,
	},
	{
		key = "x",
		name = "Skip the question, or not",
		can = has_items,
		run = function(s, card)
			local item = card.items[s.item]
			local text, skip = reply(s, item)
			s.drafts[item.id] = { text = text, skip = not skip }
			s.inside = true
			arrange(s)
		end,
	},
	{
		key = "A",
		name = "Auto: how far it goes without you",
		can = function(card)
			return #card.steps > 0
		end,
		run = function(s, card)
			local on = {}
			for _, step in if card.auto then card.auto.steps else {} do
				on[step] = true
			end
			set_mode(s, { kind = "auto", id = card.id, on = on, touched = false })
		end,
	},
	{
		key = "b",
		name = "Open the pull request",
		can = has_pr,
		run = function(s, card)
			s.does.url(card.pr.url)
			s.note = "Opened pull request " .. card.pr.number
		end,
	},
	{
		key = "Y",
		name = "Copy the link of the pull request",
		can = has_pr,
		run = function(s, card)
			s.does.copy(card.pr.url)
			s.note = "Copied " .. card.pr.url
		end,
	},
	{
		key = "d",
		name = "Drop it",
		can = function(card)
			return can_move(card, "dropped")
		end,
		run = function(s, card)
			move_to(s, card.id, "dropped")
		end,
	},
	{
		key = "p",
		name = "Profile of omp",
		can = function(card)
			return #card.profiles > 0
		end,
		run = function(s, card)
			local set = card.profile.override
			local items = { { name = "", label = "As the project", current = not set } }
			for _, name in card.profiles do
				table.insert(items, { name = name, label = name, current = set and card.profile.name == name })
			end
			local running = card.agent ~= nil and card.agent.active
			s.does.pick({
				placeholder = "Profile of omp" .. (if running then ", from the next start of its worker" else ""),
				icon = "user",
				action = "use it",
				items = items,
			}, function(item)
				run(s, { "profile", card.id, if item.name == "" then "--clear" else item.name }, nil, function()
					s.note = "Profile: " .. item.label
				end)
			end)
		end,
	},
	{
		key = "l",
		name = "Labels",
		can = always,
		run = function(s, card)
			choose_labels(s, card.id)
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
		run = function(s, card)
			run(s, { "plan", card.id, "-", "--check" }, nil, function()
				open(s, "plan", card)
			end, function(why)
				-- refused because a planner is in that pane
				if card.planner_pane and string.find(why, card.planner_pane, 1, true) then
					open(s, "plan", card, card.planner_pane)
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
		run = function(s, card)
			-- pair_pane outlives the session, which `pair` then goes on with
			open(s, "pair", card, if together(card) and card.agent.active then card.pair_pane else nil)
		end,
	},
}

local function act(s: State, card: Card, key: string)
	for _, action in ACTIONS do
		if action.key == key and action.can(card) then
			action.run(s, card)
		end
	end
end

-- ── what is not about a card ───────────────────────────────────────────────

-- The list a new card goes on: of the project the board shows, else of the folder of the pane under the popup, else of
-- the selected card.
local function list_for(s: State, lists: { any }): string
	local function at(repo: string?): string?
		for _, list in lists do
			if list.repo == repo then
				return list.name
			end
		end
		return nil
	end
	local found: string? = nil
	for part in string.gmatch(s.here, "[^/]+") do
		found = at(part) or found
	end
	local card = selected(s)
	return at(s.repo) or found or at(card and card.repo) or lists[1].name
end

-- Opens the sheet for a card that is new; `command` gives the words for `dispatch`, and `said` what to tell after it.
local function ask_new(
	s: State,
	mode: any,
	lists: { any },
	command: (mode: Mode, other: boolean) -> { string },
	said: (mode: Mode, other: boolean, out: string) -> string?
)
	if #lists == 0 then
		s.note = "The lists are not read yet"
		return
	end
	mode.list, mode.lists = list_for(s, lists), lists
	mode.send = function(mode: Mode, other: boolean)
		local presses = s.presses
		run(s, command(mode, other), mode.text, function(out)
			s.follow = string.match(out, "%S+")
			arrange(s) -- it may be here already
			reveal(s)
			s.note = said(mode, other, out)
		end, function()
			keep(s, mode, presses)
			return false
		end)
	end
	ask(s, mode)
end

local function new_idea(s: State)
	ask_new(
		s,
		{
			key = "todo",
			title = "New idea",
			hint = "The first line is its title",
			icon = "lightbulb",
			action = "save the idea",
			other = "card in Mine", -- what Alt+Enter does
			again = "o",
		},
		s.lists,
		function(mode, mine)
			return { if mine then "mine" else "todo", mode.list }
		end,
		function(mode, mine)
			return (if mine then "In Mine on " else "Added to ") .. mode.list
		end
	)
end

type Ending = { key: string, finish: string, name: string, icon: string }
local ENDINGS: { Ending } = {
	{ key = "t", finish = "review", name = "Quick task, ends in review", icon = "eye" },
	{ key = "m", finish = "merge", name = "Quick task, then merge", icon = "merge" },
	{ key = "d", finish = "deploy", name = "Quick task, then merge and deploy", icon = "rocket" },
}

local function quick_task(s: State, ending: Ending)
	local lists = {}
	for _, list in s.lists do
		if list.works then
			table.insert(lists, list)
		end
	end
	ask_new(
		s,
		{
			key = "quick",
			title = ending.name,
			hint = "What the worker must do",
			icon = ending.icon,
			action = "start it",
			again = "t" .. ending.key,
		},
		lists,
		function(mode)
			return { "quick", ending.finish, "--list", mode.list }
		end,
		function(_, _, out)
			return first_line(out)
		end
	)
end

-- ── projects ───────────────────────────────────────────────────────────────

local function list_named(s: State, name: string?): board.List?
	for _, list in s.lists do
		if list.name == name then
			return list
		end
	end
	return nil
end

local function profile_items(s: State, current: string?): { any }
	local items = {}
	for _, name in s.profiles do
		table.insert(items, { label = name, current = name == current })
	end
	return items
end

local function choose_profile(s: State, list: board.List)
	s.does.pick({
		placeholder = "Profile of omp for " .. list.name,
		icon = "user",
		action = "use it",
		items = profile_items(s, list.profile),
	}, function(item)
		run(s, { "profile", list.name, item.label }, nil, function()
			local now = list_named(s, list.name)
			if now then
				now.profile = item.label
			end
			s.note = `Profile of {list.name}: {item.label}`
		end)
	end)
end

local add_project: (s: State) -> ()

local function clone(s: State, adding: board.Adding)
	adding.running = true
	local presses = s.presses
	run(s, { "project", "add", adding.link, "--profile", adding.profile :: string }, nil, function(out)
		s.adding = nil
		local name = first_line(out) :: string
		s.note = "Added " .. name
		board.show_project(s, name)
	end, function()
		adding.running = false
		if s.presses == presses and not s.mode then
			add_project(s)
		else
			s.note = "The link is kept, P a opens it"
		end
		return false
	end, true)
end

-- Asks for the link, then for the profile. The link stays until its project is there.
function add_project(s: State)
	local before = s.adding
	if before and before.running then
		s.note = `Still adding {before.link}`
		return
	end
	s.does.prompt({
		placeholder = "Link to a repo on GitHub, or OWNER/REPO",
		icon = "folder",
		action = "choose its profile",
		value = if before then before.link else nil,
	}, function(text)
		local link = string.match(text, "^%s*(.-)%s*$") or ""
		if link == "" then
			s.adding = nil
			return
		end
		local adding: board.Adding = { link = link, profile = if before then before.profile else nil, running = false }
		s.adding = adding
		s.does.pick({
			placeholder = "Profile of omp for the new project",
			icon = "user",
			action = "add the project",
			items = profile_items(s, adding.profile or "default"),
		}, function(item)
			adding.profile = item.label
			clone(s, adding)
		end)
	end)
end

-- The menu of the shown project. On All, or when two projects have the same name on the board, he chooses one first.
local function project_menu(s: State)
	if not s.loaded then
		s.note = "The projects are not read yet"
		return
	end
	local lists = {}
	for _, list in s.lists do
		if list.repo == s.repo or (s.repo == nil and list.works) then
			table.insert(lists, list)
		end
	end
	if s.repo and #lists == 1 then
		set_mode(s, { kind = "project", list = lists[1].name })
		return
	end
	local items = {}
	for _, list in lists do
		table.insert(items, { label = list.name, icon = "folder", list = list.name })
	end
	table.insert(items, { label = "Add a project", icon = "plus" })
	s.does.pick(
		{ placeholder = "Which project?", icon = "folder", action = "open its settings", items = items },
		function(item)
			if item.list then
				set_mode(s, { kind = "project", list = item.list })
			else
				add_project(s)
			end
		end
	)
end

-- ── the workers ────────────────────────────────────────────────────────────

-- The kill switch.
local function pause(s: State)
	if s.paused or s.pausing then
		confirm(s, nil, "Let the workers go on?", function()
			run(s, { "resume" }, nil, function()
				s.paused, s.pausing = nil, false
				s.note = "The workers go on"
			end)
		end)
		return
	end
	s.pausing = true
	run(s, { "pause" }, nil, function(out)
		if s.pausing then
			s.paused, s.pausing = out, false
		end
	end, function()
		s.pausing = false
		return false
	end)
end

-- One command at a time, so that quick presses can't arrive in another order.
local function set_workers(s: State, limit: number)
	s.setting = true
	run(s, { "workers", tostring(limit) }, nil, function()
		s.setting = false
		if s.workers then
			s.workers.limit = limit
		end
		if s.limit and s.limit ~= limit then
			set_workers(s, s.limit)
		else
			s.limit = nil
		end
	end, function()
		s.setting, s.limit = false, nil
		return false
	end)
end

local function change_workers(s: State, by: number)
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
		set_workers(s, limit)
	end
end

local KEYS: { [string]: (s: State) -> () } = {
	space = function(s)
		local card = selected(s)
		if card then
			set_mode(s, { kind = "card", id = card.id })
		end
	end,
	enter = function(s)
		local card = selected(s)
		if card and card.planner and s.inside then
			act(s, card, "o")
		else
			board.press(s, "enter")
		end
	end,
	o = new_idea,
	t = function(s)
		set_mode(s, { kind = "quick" })
	end,
	P = project_menu,
	u = undo,
	["+"] = function(s)
		change_workers(s, 1)
	end,
	["-"] = function(s)
		change_workers(s, -1)
	end,
}

-- ── the modes ──────────────────────────────────────────────────────────────

-- What ./ui.luau draws of a mode. `rows`: the key and what it does; a click presses the key.
type View = {
	title: string,
	rows: { { string } }?,
	under: string?, -- the card in the list that the rows are drawn under
	[string]: any,
}
type Kind = {
	hints: { { string } }, -- key, what it does; also buttons
	view: (s: State, mode: Mode, card: Card?) -> View,
	key: (s: State, mode: Mode, key: string, card: Card?) -> (),
}

local STEP_NAME = {
	approve = "Approve: start as soon as its plan is ready",
	merge = "Merge: when the agent review is good",
	deploy = "Deploy: to the machines you choose",
	off = "Off: here it can only be turned off, as a whole",
}

local function tick(on: boolean?): string
	return if on then "☑ " else "☐ "
end

local BACK = { "h", "h back" }

local PROJECT_ENDINGS = {
	{ key = "m", ending = "merge", name = "approving merges the pull request" },
	{ key = "d", ending = "review", name = "approving only takes it out of draft" },
}

local MODES: { [string]: Kind } = {
	card = {
		hints = { BACK },
		view = function(_, _, card)
			local rows = {}
			for _, action in ACTIONS do
				if card and action.can(card) then
					local name = action.name
					table.insert(rows, { action.key, if type(name) == "function" then name(card) else name })
				end
			end
			return { title = if card then card.title else "", rows = rows }
		end,
		key = function(s, _, key, card)
			set_mode(s, nil)
			if card then
				act(s, card, key)
			end
		end,
	},
	move = {
		hints = { BACK },
		view = function(s, mode, card)
			local rows = {}
			for _, move in if card then card.moves else {} do
				table.insert(rows, { LETTER[move.to], NAME[move.to], move.why })
			end
			return { title = "Move it to", rows = rows, under = if s.inside then nil else mode.id }
		end,
		key = function(s, _, key, card)
			set_mode(s, nil)
			for _, move in if card then card.moves else {} do
				if card and LETTER[move.to] == key then
					start_move(s, card.id, move.to)
				end
			end
		end,
	},
	confirm = {
		hints = { { "enter", "Enter yes" }, { "h", "h no" } },
		view = function(_, mode)
			return { title = mode.text }
		end,
		key = function(s, mode, key)
			if key == "h" then
				set_mode(s, nil)
			elseif key == "enter" then
				set_mode(s, nil)
				mode.act()
			end
		end,
	},
	no_edit = {
		hints = { BACK },
		view = function(_, mode)
			return { title = mode.text, rows = { { "c", "Write a comment instead" } } }
		end,
		key = function(s, _, key, card)
			set_mode(s, nil)
			if card and key == "c" then
				act(s, card, key)
			end
		end,
	},
	machines = {
		hints = { { "enter", "Enter go on" }, BACK },
		view = function(_, mode)
			local rows = {}
			for _, name in mode.machines do
				table.insert(rows, { string.sub(name, 1, 1), tick(mode.on[name]) .. name })
			end
			table.insert(rows, { "a", "all" })
			return { title = mode.title, rows = rows }
		end,
		key = function(s, mode, key)
			if key == "h" then
				set_mode(s, nil)
				return
			end
			local all, letter = true, key == "a"
			for _, name in mode.machines do
				all = all and mode.on[name] == true
				letter = letter or key == string.sub(name, 1, 1)
			end
			if not letter and key ~= "enter" then
				return
			end
			if mode.stop then
				mode.stop()
				mode.stop = nil
			end
			local hosts = {}
			for _, name in mode.machines do
				if key == "a" then
					mode.on[name] = not all
				elseif key == string.sub(name, 1, 1) then
					mode.on[name] = not mode.on[name]
				end
				if mode.on[name] then
					table.insert(hosts, name)
				end
			end
			if #hosts > 0 and key == "enter" then
				mode.done(hosts)
			elseif #hosts > 0 then
				mode.stop = s.does.after(CHORD_MS, function()
					mode.stop = nil
					mode.done(hosts)
					s.does.draw()
				end)
			end
		end,
	},
	auto = {
		hints = { { "enter", "Enter save" }, BACK },
		view = function(_, mode, card)
			local rows = {}
			local steps = if card then card.steps else {}
			if card and card.auto and steps[1] == "off" then
				for _, step in card.auto.steps do
					table.insert(rows, { "", tick(not mode.on.off) .. STEP_NAME[step] })
				end
			end
			for _, step in steps do
				table.insert(rows, { string.sub(step, 1, 1), tick(mode.on[step]) .. STEP_NAME[step] })
			end
			return { title = "Without you, this card may", rows = rows, wide = true }
		end,
		key = function(s, mode, key, card)
			if key == "h" or not card then
				set_mode(s, nil)
				return
			end
			if key ~= "enter" then
				for at, step in card.steps do
					if string.sub(step, 1, 1) == key then
						local on = not mode.on[step]
						mode.touched = true
						for i, other in card.steps do
							if (on and i <= at) or (not on and i >= at) then
								mode.on[other] = on
							end
						end
					end
				end
				return
			end
			set_mode(s, nil)
			if not mode.touched or (card.steps[1] == "off" and not mode.on.off) then
				return
			end
			local last = "off"
			for _, step in card.steps do
				last = if mode.on[step] then step else last
			end
			local function save(hosts: { string })
				local args = { "auto", card.id, last }
				table.move(hosts, 1, #hosts, 4, args)
				run(s, args, nil, function()
					s.note = "auto: " .. last .. (if #hosts > 0 then " to " .. table.concat(hosts, ", ") else "")
				end)
			end
			if last == "deploy" then
				local before = if card.auto then card.auto.hosts else {}
				choose_machines(s, card, "Deploy it to", before, function(hosts)
					local text = "Merge it and deploy it to "
						.. table.concat(hosts, ", ")
						.. " without asking you again?"
					confirm(s, card.id, text, function()
						save(hosts)
					end)
				end)
			else
				save({})
			end
		end,
	},
	quick = {
		hints = { BACK },
		view = function()
			local rows = {}
			for _, ending in ENDINGS do
				table.insert(rows, { ending.key, ending.name })
			end
			return { title = "Quick task, without a planner", rows = rows }
		end,
		key = function(s, _, key)
			set_mode(s, nil)
			for _, ending in ENDINGS do
				if ending.key == key then
					quick_task(s, ending)
				end
			end
		end,
	},
	project = {
		hints = { BACK },
		view = function(s, mode)
			local rows = {}
			local list = list_named(s, mode.list)
			if list and list.works then
				table.insert(rows, { "p", "Profile of omp: " .. list.profile })
				for _, choice in PROJECT_ENDINGS do
					if choice.ending == list.ending then
						table.insert(rows, { "e", "Ending: " .. choice.name })
					end
				end
			end
			table.insert(rows, { "a", "Add a project" })
			return { title = mode.list, rows = rows }
		end,
		key = function(s, mode, key)
			set_mode(s, nil)
			local list = list_named(s, mode.list)
			if key == "a" then
				add_project(s)
			elseif key == "p" and list and list.works then
				choose_profile(s, list)
			elseif key == "e" and list and list.works then
				set_mode(s, { kind = "ending", list = list.name })
			end
		end,
	},
	ending = {
		hints = { BACK },
		view = function(s, mode)
			local rows = {}
			local list = list_named(s, mode.list)
			for _, choice in PROJECT_ENDINGS do
				local on = list ~= nil and list.ending == choice.ending
				table.insert(rows, { choice.key, tick(on) .. choice.name })
			end
			return { title = "Ending of the cards of " .. mode.list, rows = rows }
		end,
		key = function(s, mode, key)
			set_mode(s, nil)
			for _, choice in PROJECT_ENDINGS do
				if choice.key == key then
					run(s, { "project", "ending", mode.list, choice.ending }, nil, function()
						local list = list_named(s, mode.list)
						if list then
							list.ending = choice.ending
						end
						s.note = `{mode.list}: {choice.name}`
					end)
				end
			end
		end,
	},
}

local WRITE_HINTS =
	{ { "enter", "Enter send" }, { "", "Shift+Enter new line" }, { "esc", "Esc close, the text stays" } }

local function press_in_field(s: State, mode: Mode, key: string)
	local card = card_of(s, mode.id)
	if key == "enter" and card then
		send_comment(s, card)
	elseif key == "esc" or key == "tab" then
		set_mode(s, nil)
	end
end

local function change_list(s: State, mode: Mode)
	local items = {}
	for _, list in mode.lists do
		table.insert(items, { label = list.name, current = list.name == mode.list })
	end
	local question = { placeholder = "Project of the new card", icon = "folder", action = "use it", items = items }
	s.does.pick(question, function(item)
		mode.list = item.label
	end)
end

local function press_in_sheet(s: State, mode: Mode, key: string)
	local other = key == "alt+enter"
	if key == "tab" and mode.list then
		change_list(s, mode)
	elseif (key == "enter" or (other and mode.other)) and string.find(mode.text, "%S") then
		set_mode(s, nil, true)
		mode.send(mode, other)
	end
end

-- ── what ./window.luau calls ───────────────────────────────────────────────

-- True when the key closes the popup.
function actions.press(s: State, key: string): boolean
	s.presses += 1
	local mode = s.mode
	if mode and mode.kind == "write" then
		press_in_field(s, mode, key)
		return false
	elseif key == "alt+w" or s.pending == "alt+w" then
		return board.press(s, key)
	end
	s.note = nil
	if mode and mode.kind == "ask" then
		press_in_sheet(s, mode, key)
	elseif key == "!" then
		s.help, s.pending = false, nil
		set_mode(s, nil)
		pause(s)
	elseif mode then
		MODES[mode.kind].key(s, mode, key, card_of(s, mode.id))
	elseif not s.help and not s.pending and KEYS[key] then
		KEYS[key](s)
	else
		return board.press(s, key)
	end
	return false
end

-- What is in the field with `key` now.
function actions.typed(s: State, key: string, text: string)
	local mode = s.mode
	if mode and mode.key == key and mode.text ~= text then
		s.presses += 1
		mode.text = text
	end
end

-- What is in the field for a comment; `about` is its `gen` and card.
function actions.commented(s: State, about: string, text: string)
	local gen, id = string.match(about, "^(%d+) (.*)$")
	local write = write_of(s, id :: string)
	if write.gen == tonumber(gen) and write.text ~= text then
		s.presses += 1
		write.text, write.says, write.bad = text, nil, false
	end
end

-- Escape leaves the field first. False when he was not in it.
function actions.leave_field(s: State): boolean
	if s.mode and s.mode.kind == "write" then
		s.presses += 1
		set_mode(s, nil)
		return true
	end
	return false
end

-- The sheet was closed without sending.
function actions.leave(s: State)
	local mode = s.mode
	if mode and mode.kind == "ask" then
		s.presses += 1
		set_mode(s, nil)
		s.note = nil
		local texts = s.texts[mode.key]
		if texts and #texts > 0 then
			say_kept(s, mode)
		end
	end
end

function actions.got(s: State, now: any)
	board.got(s, now)
	local mode = s.mode
	if not mode or mode.kind == "ask" or not mode.id then
		return
	end
	local card = if mode.kind == "write" then selected(s) else card_of(s, mode.id)
	if not card or card.id ~= mode.id or (mode.kind == "write" and not can_write(card)) then
		set_mode(s, nil)
	end
end

function actions.closed(s: State)
	s.presses += 1 -- what fails now must not open its field over something else
	set_mode(s, nil)
	board.closed(s)
end

-- ── the mouse ──────────────────────────────────────────────────────────────

local function clicked(s: State)
	s.presses += 1
	set_mode(s, nil)
end

function actions.pick(s: State, id: string)
	clicked(s)
	board.pick(s, id)
end

function actions.pick_item(s: State, item: number)
	clicked(s)
	board.pick_item(s, item)
end

function actions.pick_repo(s: State, repo: string)
	clicked(s)
	board.pick_repo(s, repo)
end

-- A click on a card that another one waits for.
function actions.jump(s: State, id: string)
	clicked(s)
	board.jump(s, id)
end

-- A click on the badge of a card outside the board.
function actions.visit(s: State, id: string)
	clicked(s)
	s.note, s.help, s.pending = nil, false, nil
	board.visit(s, id)
end

-- The field got the focus.
function actions.write(s: State)
	local card = selected(s)
	if card and not (s.mode and s.mode.kind == "write" and s.mode.id == card.id) then
		clicked(s)
		act(s, card, "c")
	end
end

function actions.planner(s: State)
	clicked(s)
	local card = selected(s)
	if card then
		act(s, card, "o")
	end
end

function actions.drop(s: State, id: string, to: string)
	clicked(s)
	local card = card_of(s, id)
	if card and card.column ~= to then
		s.note, s.sel, s.inside = nil, id, false
		arrange(s)
		start_move(s, id, to)
	end
end

function actions.model(s: State): any
	local out = board.model(s)
	local mode = s.mode
	local card = selected(s)
	if card and can_write(card) then
		out.write = write_model(s, card)
	end
	if mode and mode.kind == "write" then
		out.writing, out.hints = true, WRITE_HINTS
	elseif mode and mode.kind == "ask" then
		out.sheet = {
			sheet = mode.key,
			title = mode.title,
			hint = mode.hint,
			icon = mode.icon,
			text = mode.text,
			list = mode.list,
			action = mode.action,
			other = mode.other,
		}
	elseif mode then
		local kind = MODES[mode.kind]
		out.mode = kind.view(s, mode, card_of(s, mode.id))
		out.hints = kind.hints
	end
	return out
end

return actions
