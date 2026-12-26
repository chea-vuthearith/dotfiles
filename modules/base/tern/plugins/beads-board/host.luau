--!strict
-- What ./link.luau of any window asks: `dispatch` on the machine this runs on. And the block "list", the cards beside a
-- program that ./window.luau opened here.
local board = require("./board")
local programs = require("./dispatch")
local dispatch = programs.dispatch

local LINES = 200 -- of a worker that are kept
local HOLD_MS = 8000 -- until an answer without lines, so that a window notices when none come
local UNASKED_MS = 60000
local RETRY_MS = 5000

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
		{ stdin = ev.data.stdin or "", timeout_ms = programs.answer_ms },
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

-- ── the list beside a program ──────────────────────────────────────────────

-- `where`: HOST:PANE of the program, as in `planner_pane`.
type Beside = { s: board.State, cx: BlockCx, card: string, where: string, focus: number, stop: () -> () }

local lists: { [number]: Beside } = {} -- by their pane
local OPENS = { enter = true, l = true, right = true }

local function runs(pane: number?): boolean
	for _, other in tern.pane.list() do
		if other.pane == pane then
			return true
		end
	end
	return false
end

local function pane_of(where: string): number?
	return tonumber(string.match(where, ":(%d+)$"))
end

local function host_of(where: string?): string?
	return string.match(where or "", "^(.*):%d+$")
end

-- Every board that `dispatch watch` prints, until the returned function is called.
local function watch(got: (now: any) -> (), lost: (why: string) -> ()): () -> ()
	local stopped = false
	local data = { seen = 0 }
	local ask: () -> ()
	local ev = { data = data }
	function ev.reply(_, answer: any)
		if stopped then
			return
		elseif answer.error then
			tern.timer(RETRY_MS, ask)
			lost(answer.error)
			return
		end
		data.seen = answer.seen
		ask()
		if #answer.lines > 0 then
			got(tern.json.decode(answer.lines[#answer.lines]))
		end
	end
	function ask()
		if not stopped then
			listen(ev, { "watch" })
		end
	end
	ask()
	return function()
		stopped = true
	end
end

-- Whether the program of this tab is about the card: it was opened on it, or the planner took it up later.
local function is_here(list: Beside, card: board.Card): boolean
	return card.id == list.card or card.planner_pane == list.where or card.pair_pane == list.where
end

-- ./window.luau does it in the windows that show this list.
local function go_to(list: Beside, card: board.Card)
	local id, there = card.id, card.planner_pane
	local function to(pane: string)
		list.cx:open(`beads-board:pane/{id}/{pane}`)
	end
	local function popup()
		list.cx:open("beads-board:show/" .. id)
	end
	if is_here(list, card) then
		to(list.where)
	elseif there and host_of(there) == host_of(list.where) then
		-- `planner_pane` outlives the planner; `dispatch plan` refuses while one is in that pane
		tern.process.run({ dispatch, "plan", id, "-", "--check" }, { stdin = "" }, function(result)
			if result.status ~= 0 and string.find(result.stderr, there, 1, true) then
				to(there)
			else
				popup()
			end
		end)
	else
		popup()
	end
end

local block: BlockDef<Beside> = {
	init = function(cx, args)
		local s = board.new({} :: any) -- no key that ./ui.luau takes here needs a window
		local list: Beside = { s = s, cx = cx, card = args[1], where = args[2], focus = 0, stop = function() end }
		if not runs(pane_of(list.where)) then
			cx:exit(0)
			return list
		end
		lists[cx.pane] = list
		list.stop = watch(function(now)
			local first = not s.loaded
			board.got(s, now)
			if first then
				board.show(s, list.card)
			end
			cx:render()
		end, function(why)
			board.lose(s, why)
			cx:render()
		end)
		return list
	end,
	model = function(list)
		local marks = {}
		for _, card in list.s.cards do
			if is_here(list, card) then
				marks[card.id] = true
			end
		end
		return board.beside(list.s, marks, list.focus)
	end,
	event = function(list, ev)
		local s = list.s
		local card = if ev.ev == "press" then board.selected(s) else board.card_of(s, ev.value)
		if ev.ev == "press" and not OPENS[ev.value] then
			board.press(s, ev.value)
		elseif card and ev.ev == "jump" then
			board.jump(s, card.id)
		elseif card then
			board.show(s, card.id)
			go_to(list, card)
		end
	end,
	unmount = function(list, cx)
		list.stop()
		lists[cx.pane] = nil
	end,
}
tern.block.define("list", block)

tern.on("pane_exited", function(ev)
	for _, list in lists do
		if pane_of(list.where) == ev.pane then
			list.cx:exit(0)
		end
	end
end)

tern.on("message", function(ev)
	local data = ev.data
	if data.op == "run" then
		run_for(ev)
	elseif data.op == "watch" then
		listen(ev, { "watch" })
	elseif data.op == "follow" then
		listen(ev, { "follow", data.card })
	elseif data.op == "focus" then
		local list = lists[data.pane]
		if list then
			list.focus += 1
			list.cx:render()
		end
	end
end)

tern.on("unload", function()
	for key, feed in feeds do
		end_feed(key, feed)
	end
end)
