--!strict
-- What ./link.luau of any window asks: `dispatch` on the machine this runs on.
local programs = require("./dispatch")
local dispatch = programs.dispatch

local LINES = 200 -- of a worker that are kept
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

tern.on("message", function(ev)
	local data = ev.data
	if data.op == "run" then
		run_for(ev)
	elseif data.op == "watch" then
		listen(ev, { "watch" })
	elseif data.op == "follow" then
		listen(ev, { "follow", data.card })
	end
end)

tern.on("unload", function()
	for key, feed in feeds do
		end_feed(key, feed)
	end
end)
