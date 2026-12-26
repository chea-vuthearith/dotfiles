--!strict
-- The way from a window to `dispatch` on the server: Tern's own connection to that host, whose ./host.luau answers.
-- Nothing in here waits; callbacks get a fresh `cx` as their last argument.
local programs = require("./dispatch")

local SOON_MS = 250
local RETRY_MS = 5000
local HELD_MS = 12000 -- for an answer that ./host.luau gives after HOLD_MS at the latest
local CONNECTING = "Connecting to the server"

local link = {}

local function find(cx: WindowCx): ManagedHost?
	for _, host in cx.hosts:list() do
		if
			host.address == programs.host
			or string.lower(host.name) == programs.host
			or (programs.host == "local" and host.kind == "local")
		then
			return host
		end
	end
	return nil
end

-- Tern shows a host once it is added; the user stays where he was.
local function add(cx: WindowCx)
	local was = cx.sessions:current().id
	cx.hosts:add(programs.host):next(function(_, _, cx)
		local host = cx and find(cx)
		if cx and host and host.current and not table.find(host.sessions, was) then
			for _, session in cx.sessions:list() do
				if session.id == was then
					cx.sessions:switch(was)
				end
			end
		end
	end)
end

-- The id of the server when it can be asked, else why not. Connects to it when nothing else does.
function link.server(cx: WindowCx): (number?, string?)
	local host = find(cx)
	if not host then
		add(cx)
		return nil, CONNECTING
	elseif host.state == "connected" or host.state == "stalled" then
		return host.id, nil
	elseif host.state == "verify" then
		return nil, "Open Switch host and trust the server first"
	elseif host.state == "connecting" then
		return nil, CONNECTING
	end
	if host.state == "failed" then -- Tern tries again by itself only after it was connected
		if not host.current then
			cx.hosts:disconnect(host.id) -- adding a host that failed shows it at once
		end
		add(cx)
	end
	local why = if host.detail then host.detail.error else nil
	-- the first sentence, without the advice in brackets
	return nil,
		if why then string.gsub(string.gsub(why, " %(.*", ""), "%. .*", "") else "The connection to the server is lost"
end

local function reach(cx: WindowCx, go: (id: number?, why: string?, cx: WindowCx) -> ())
	local id, why = link.server(cx)
	if why == CONNECTING then
		tern.timer(SOON_MS, function(cx)
			reach(cx :: WindowCx, go)
		end)
	else
		go(id, why, cx)
	end
end

-- Runs `dispatch` with `args`; `slow` ones may take minutes. `done` gets the status -1 when it is not known whether it ran, or when it did not.
function link.run(
	cx: WindowCx,
	args: { string },
	stdin: string?,
	done: (status: number, out: string, err: string, cx: WindowCx) -> (),
	slow: boolean?
)
	local limit = if slow then programs.slow_ms else programs.answer_ms
	reach(cx, function(id, why, cx)
		if not id then
			done(-1, "", why :: string, cx)
			return
		end
		local message = { op = "run", args = args, stdin = stdin, timeout_ms = limit }
		cx.hosts:send(id, message, { timeout_ms = limit }):next(function(answer: any, err, cx)
			if answer then
				done(answer.status, answer.stdout, answer.stderr, cx :: WindowCx)
			elseif string.find(err :: string, "timed out", 1, true) then
				local seconds = limit // 1000
				done(
					-1,
					"",
					`No answer for {seconds} seconds. Look whether it worked before you try again`,
					cx :: WindowCx
				)
			else
				done(-1, "", err :: string, cx :: WindowCx)
			end
		end)
	end)
end

type Lost = (why: string, cx: WindowCx) -> ()

local function listen(
	cx: WindowCx,
	message: { [string]: any },
	got: (entries: { any }, cx: WindowCx) -> (),
	lost: Lost
): () -> ()
	local stopped = false
	message.seen = 0
	local function ask(cx: WindowCx)
		if stopped then
			return
		end
		reach(cx, function(id, why, cx)
			if stopped then
				return
			end
			local function lose(why: string, cx: WindowCx)
				tern.timer(RETRY_MS, function(cx)
					ask(cx :: WindowCx)
				end)
				lost(why, cx)
			end
			if not id then
				lose(why :: string, cx)
				return
			end
			cx.hosts:send(id, message, { timeout_ms = HELD_MS }):next(function(answer: any, err, next_cx)
				local cx = next_cx :: WindowCx
				if stopped then
					return
				elseif not answer then
					local _, down = link.server(cx)
					lose(
						down
							or if string.find(err :: string, "timed out", 1, true)
								then "The server does not answer"
								else err :: string,
						cx
					)
					return
				elseif answer.error then
					lose(answer.error, cx)
					return
				end
				message.seen = answer.seen
				ask(cx) -- first, as `got` may fail
				local entries = {}
				for _, line in answer.lines do
					local read, entry = pcall(tern.json.decode, line)
					if read and type(entry) == "table" then
						table.insert(entries, entry)
					end
				end
				if #entries > 0 then
					got(entries, cx)
				end
			end)
		end)
	end
	ask(cx)
	return function()
		stopped = true
	end
end

-- Every board that `dispatch watch` prints, until the returned function is called.
function link.watch(cx: WindowCx, got: (board: any, cx: WindowCx) -> (), lost: Lost): () -> ()
	return listen(cx, { op = "watch" }, function(boards, cx)
		got(boards[#boards], cx)
	end, lost)
end

-- What `dispatch follow` prints about the worker of `card`, all that is new at once, until the returned function is
-- called. An entry with `new` starts it again from the beginning.
function link.follow(cx: WindowCx, card: string, got: (entries: { any }, cx: WindowCx) -> (), lost: Lost): () -> ()
	return listen(cx, { op = "follow", card = card }, got, lost)
end

return link
