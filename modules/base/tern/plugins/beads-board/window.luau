--!strict
-- The board as a popup over whatever is shown (alt+w>b in base/tern.nix). Its state stays here while it is closed.
local board = require("./board")
local link = require("./link")

local MOUNT = "board"
local FOLLOW_MS = 200 -- how long a card must be open before its worker is followed

local s = board.new()
local open = false
local stop_watch: (() -> ())? = nil
local stop_follow: (() -> ())? = nil
local wait_follow: TimerHandle? = nil

local function draw()
	tern.ui.update(MOUNT, board.model(s))
end

local function end_follow()
	if wait_follow then
		wait_follow:cancel()
	end
	if stop_follow then
		stop_follow()
	end
	wait_follow, stop_follow = nil, nil
	board.follow(s, nil)
end

-- Follows the worker of the selected card and no other. Called after everything that may select another one.
local function follow()
	local card = board.selected(s)
	local id = if card then card.id else nil
	if (if s.live then s.live.id else nil) == id then
		return
	end
	end_follow()
	board.follow(s, id)
	if id then
		wait_follow = tern.timer(FOLLOW_MS, function(cx)
			wait_follow = nil
			stop_follow = link.follow(cx :: WindowCx, id, function(entries)
				board.said(s, entries)
				draw()
			end, function(why)
				board.unheard(s, why)
				draw()
			end)
		end)
	end
end

local function closed()
	open = false
	if stop_watch then
		stop_watch()
		stop_watch = nil
	end
	end_follow()
end

local function hide()
	tern.ui.unmount(MOUNT)
	closed()
end

local DOES: { [string]: (value: string) -> () } = {
	press = function(key)
		if board.press(s, key) then
			hide()
		end
	end,
	search = function(query)
		board.search(s, query)
	end,
	searched = function()
		board.searched(s)
	end,
	pick = function(id)
		board.pick(s, id)
	end,
	item = function(at)
		board.pick_item(s, tonumber(at) :: number)
	end,
	repo = function(repo)
		board.pick_repo(s, repo)
	end,
}

local function show(cx: WindowCx)
	open = true
	board.opened(s)
	tern.ui.mount(MOUNT, {
		ui = "board",
		slot = "overlay.modal",
		model = board.model(s),
		event = function(ev)
			local does = DOES[ev.ev]
			if does then
				does(ev.value)
				if open then
					follow()
					draw()
				end
			end
		end,
		closed = function(reason, why, cx)
			closed()
			if reason == "failed" then
				cx:toast("error", "The board stopped", why)
			end
		end,
	})
	follow()
	stop_watch = link.watch(cx, function(now)
		board.got(s, now)
		follow()
		draw()
	end, function(why)
		board.lose(s, why)
		draw()
	end)
end

tern.command({
	id = "open",
	title = "Open or close the board",
	run = function(cx)
		if open then
			hide()
		else
			show(cx)
		end
	end,
})
