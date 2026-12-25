--!strict
-- The board as a popup over whatever is shown (alt+w>b in base/tern.nix). Its state stays here while it is closed.
local actions = require("./actions")
local board = require("./board")
local link = require("./link")
local programs = require("./dispatch")

local MOUNT = "board"
local HOST_IDS = 2 ^ 46 -- a pane of a remote host has its id there plus a multiple of this
local FOLLOW_MS = 200 -- how long a card must be open before its worker is followed

local open = false
local now: WindowCx -- of the event or answer that is being handled; one that is over does nothing
local stop_watch: (() -> ())? = nil
local stop_follow: (() -> ())? = nil
local wait_follow: TimerHandle? = nil

local hide: () -> ()

local function quoted(word: string): string
	return "'" .. string.gsub(word, "'", "'\\''") .. "'"
end

-- Stays open when the program failed, so that its reason can be read.
local function command(argv: { string }): string
	local words = { "sh", "-c", quoted('"$@" || { printf "\\nEnter closes this pane. "; read -r _; }'), "sh" }
	for _, word in argv do
		table.insert(words, quoted(word))
	end
	return table.concat(words, " ")
end

-- `where`: HOST:PANE
local function show_pane(cx: WindowCx, where: string): boolean
	local name, id = string.match(where, "^(.*):(%d+)$")
	for _, host in cx.hosts:list() do
		if host.name == name then
			for _, pane in host.panes do
				local found = if pane % HOST_IDS == tonumber(id) then cx.session:pane(pane) else nil
				if found then
					for _, session in host.sessions do
						for _, tab in cx.session:tabs() do
							if tab.id == found.tab and tab.session == session then
								cx.sessions:switch(session)
							end
						end
					end
					cx.layout:focus(pane)
					return true
				end
			end
		end
	end
	return false
end

local PROGRAMS = {
	edit = { programs.dispatch, "edit" },
	plan = programs.plan,
	pair = programs.pair,
}

local s: board.State
s = board.new({
	run = function(args, stdin, done)
		link.run(now, args, stdin, function(status, out, err, cx)
			now = cx
			done(status, out, err)
		end)
	end,
	after = function(ms, act)
		local timer = tern.timer(ms, function(cx)
			now = cx :: WindowCx
			act()
		end)
		return function()
			timer:cancel()
		end
	end,
	draw = function()
		if open then
			tern.ui.update(MOUNT, actions.model(s))
		end
	end,
	failed = function(why)
		if not open then
			now:toast("error", "The board could not do it", why)
		end
	end,
	open = function(what, card, pane)
		if pane then
			if not show_pane(now, pane) then
				return "It is open in the pane " .. pane .. ", which this window does not have"
			end
		else
			local server, why = link.server(now)
			if not server then
				return why
			end
			local argv = table.clone(PROGRAMS[what])
			table.insert(argv, card)
			now.hosts:terminal(server, { command = command(argv) })
		end
		hide()
		return nil
	end,
	url = function(url)
		now:open(url)
	end,
	copy = function(text)
		now:copy(text)
	end,
})
local draw = s.does.draw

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
	actions.closed(s)
end

function hide()
	if open then
		tern.ui.unmount(MOUNT)
		closed()
	end
end

local DOES: { [string]: (value: string, about: string) -> () } = {
	press = function(key)
		if actions.press(s, key) then
			hide()
		end
	end,
	text = function(text, key)
		actions.typed(s, key, text)
	end,
	search = function(query)
		board.search(s, query)
	end,
	searched = function()
		board.searched(s)
	end,
	pick = function(id)
		actions.pick(s, id)
	end,
	item = function(at)
		actions.pick_item(s, tonumber(at) :: number)
	end,
	repo = function(repo)
		actions.pick_repo(s, repo)
	end,
	choose = function(at)
		actions.choose(s, tonumber(at) :: number)
	end,
	write = function()
		actions.write(s)
	end,
	drop = function(id, column)
		actions.drop(s, id, column)
	end,
}

local function show(cx: WindowCx)
	open, now = true, cx
	local under = cx.session:pane(cx.session:focused() or 0)
	s.here = if under then under.cwd or "" else ""
	board.opened(s)
	tern.ui.mount(MOUNT, {
		ui = "board",
		slot = "overlay.modal",
		model = actions.model(s),
		event = function(ev, cx)
			now = cx
			local version, about = string.match(ev.key, "^(%d+) (.*)$")
			board.drawn(s, tonumber(version) :: number)
			local does = DOES[ev.ev]
			if does then
				does(ev.value, about :: string)
				if open then
					follow()
					draw()
				end
			end
		end,
		closed = function(reason, why, cx)
			now = cx
			closed()
			if reason == "failed" then
				cx:toast("error", "The board stopped", why)
			end
		end,
	})
	follow()
	stop_watch = link.watch(cx, function(cards, cx)
		now = cx
		actions.got(s, cards)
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
