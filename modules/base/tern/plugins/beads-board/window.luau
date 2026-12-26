--!strict
-- The board as a popup over whatever is shown (alt+w>b in base/tern.nix). Its state stays here while it is closed.
local actions = require("./actions")
local board = require("./board")
local link = require("./link")
local programs = require("./dispatch")

local LEAVE_MS = 140 -- --leave-modal of Tern, how long the popup takes to go
local REMOTE = 2 ^ 44 -- the ids of panes of other hosts are above it
local LIST = "beads-board.list" -- the block of ./host.luau
local LIST_SHARE = 0.35
local MIN_COLS = 100 -- of a tab with a list
local FOLLOW_MS = 200 -- how long a card must be open before its worker is followed

local open = false
local mount = "" -- a new one each time, as the last one may still fade
local mounts = 0
local asking = 0 -- the last question in Tern's own menu; 0 when none is open
local asked = 0
local now: WindowCx -- of the event or answer that is being handled; one that is over does nothing
local stop_watch: (() -> ())? = nil
local stop_follow: (() -> ())? = nil
local wait_follow: TimerHandle? = nil

local hide: () -> ()
local draw: () -> ()
local follow: () -> ()

local function quoted(word: string): string
	return "'" .. string.gsub(word, "'", "'\\''") .. "'"
end

-- The id that a pane has on its own host. There it is a client * 2^32 + a count; of another host Tern gives this window
-- the client * 2^20 + the count, plus a multiple of REMOTE. It has no call for this.
local function own_id(pane: number): number
	if pane < REMOTE then
		return pane
	end
	local packed = pane % REMOTE
	return packed // 2 ^ 20 * 2 ^ 32 + packed % 2 ^ 20
end

-- Stays open when the program failed, so that its reason can be read. With -m the program is the one in the foreground
-- of the pane, by which `dispatch plan` and `tern-msg` know omp; but Ctrl+Z then only stops it, and `fg` brings it back.
local RUN = [["$@"; status=$?
while [ -n "$(jobs -s)" ]; do fg >/dev/null; status=$?; done
[ "$status" = 0 ] || { printf "\nEnter closes this pane. "; read -r _; }]]

local function command(argv: { string }): string
	local words = { "sh", "-mc", quoted(RUN), "sh" }
	for _, word in argv do
		table.insert(words, quoted(word))
	end
	return table.concat(words, " ")
end

-- What the machine calls itself; Tern names a remote host after its address.
local function own_name(host: ManagedHost): string
	local hops = if host.identity then host.identity.hops else {}
	return if #hops > 0 then hops[#hops].host else host.name
end

-- Shows the pane of HOST:PANE, else says why not.
local function show_pane(cx: WindowCx, where: string): string?
	local name, id = string.match(where, "^(.*):(%d+)$")
	local connected = false
	for _, host in cx.hosts:list() do
		if own_name(host) == name then
			connected = connected or host.state == "connected"
			for _, pane in host.panes do
				local found = if own_id(pane) == tonumber(id) then cx.session:pane(pane) else nil
				if found then
					for _, session in host.sessions do
						for _, tab in cx.session:tabs() do
							if tab.id == found.tab and tab.session == session then
								cx.sessions:switch(session)
							end
						end
					end
					cx.layout:focus(pane)
					return nil
				end
			end
		end
	end
	return `It is open on {name or where}, `
		.. (if connected then "in a pane that this window does not have" else "which this window is not connected to")
end

local function host_with(cx: WindowCx, pane: number): ManagedHost?
	for _, host in cx.hosts:list() do
		if table.find(host.panes, pane) then
			return host
		end
	end
	return nil
end

-- The columns of a tab with two panes, which Tern does not tell: from the share that some of them are.
local function columns(cx: WindowCx, tab: number, left: number): number
	local function split(): any
		return (cx.session:layout(tab) :: any).root
	end
	local before = split().ratio
	cx.layout:resize(left, "right", 10)
	local after = split()
	cx.layout:set_ratio(tab, after.id, before)
	return 10 / (after.ratio - before)
end

-- The cards on the left of a program that was just opened on `card`, which keeps the focus.
local function put_list(cx: WindowCx, pane: number, card: string): number?
	local host = host_with(cx, pane)
	if not host then
		return nil
	end
	local args = { card, `{own_name(host)}:{own_id(pane)}` }
	local where = { target = pane, dir = "left", ratio = LIST_SHARE, focus = false }
	local list = cx:new_block(LIST, args, "split", where :: any)
	if columns(cx, cx.session:tab_of(pane) :: number, list) < MIN_COLS then
		cx.layout:close(list)
		return nil
	end
	return list
end

-- Where the user was when he opened a program, by its pane.
type Place = { session: number, pane: number?, card: string, list: number? }
local places: { [number]: Place } = {}
local focused = 0 -- the pane that had the focus until now

local function go_back(cx: WindowCx, place: Place)
	for _, session in cx.sessions:list() do
		if session.id == place.session then
			cx.sessions:switch(place.session)
			if place.pane and cx.session:pane(place.pane) then
				cx.layout:focus(place.pane)
			end
		end
	end
end

local PROGRAMS = {
	edit = { programs.dispatch, "edit" },
	plan = programs.plan,
	pair = programs.pair,
}

local s: board.State

-- Tern's menu takes the focus and gives it to nobody after it.
local function ask(question: Awaitable<any>, done: (answer: any) -> ())
	asked += 1
	local me = asked
	asking = me
	question:next(function(answer, _, cx)
		if asking ~= me then
			return -- another question took its place
		end
		asking, now = 0, cx :: WindowCx
		if not open then
			return
		end
		if answer ~= nil then
			done(answer)
		end
		if asking == 0 then
			s.focus += 1
		end
		follow()
		draw()
	end)
end

s = board.new({
	run = function(args, stdin, done, slow)
		link.run(now, args, stdin, function(status, out, err, cx)
			now = cx
			done(status, out, err)
		end, slow)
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
		draw()
	end,
	failed = function(why)
		if not open then
			now:toast("error", "The board could not do it", why)
		end
	end,
	open = function(what, card, pane)
		if pane then
			local why = show_pane(now, pane)
			if why then
				return why
			end
		else
			local server, why = link.server(now)
			if not server then
				return why
			end
			local argv = table.clone(PROGRAMS[what])
			table.insert(argv, card)
			local place: Place = { session = now.sessions:current().id, pane = now.session:focused(), card = card }
			local opened = now.hosts:terminal(server, { command = command(argv) })
			place.list = put_list(now, opened, card)
			places[opened] = place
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
	pick = function(question, done)
		ask(now:pick(question :: any), done)
	end,
	prompt = function(question, done)
		ask(now:prompt(question :: any), done)
	end,
})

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
function follow()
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
		local last = actions.model(s)
		last.leaving = true
		closed()
		local gone = mount
		tern.ui.update(gone, last)
		tern.timer(LEAVE_MS, function()
			tern.ui.unmount(gone)
		end)
	end
end

-- The popup has the keys until it is gone, unless the pane under it takes them.
local function leave()
	local under = now.session:focused()
	hide()
	if under then
		now.layout:focus(under)
	end
end

local DOES: { [string]: (value: string, about: string) -> () } = {
	press = function(key)
		if actions.press(s, key) then
			leave()
		end
	end,
	hide = function()
		if not actions.leave_field(s) then
			leave()
		end
	end,
	comment = function(text, about)
		actions.commented(s, about, text)
	end,
	text = function(text, key)
		actions.typed(s, key, text)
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
	jump = function(id)
		actions.jump(s, id)
	end,
	leave = function()
		actions.leave(s)
	end,
	write = function()
		actions.write(s)
	end,
	planner = function()
		actions.planner(s)
	end,
	drop = function(id, column)
		actions.drop(s, id, column)
	end,
}

-- What a mount tells: `key` is the version of the board it was drawn after, and what it is about.
local function told(ev: any, cx: WindowCx)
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
end

function draw()
	if not open then
		return
	end
	tern.ui.update(mount, actions.model(s))
end

-- `card`: the one to open it on.
local function show(cx: WindowCx, card: string?)
	open, now = true, cx
	mounts += 1
	mount = "board" .. mounts
	local under = cx.session:pane(cx.session:focused() or 0)
	s.here = if under then under.cwd or "" else ""
	board.opened(s)
	if card then
		actions.visit(s, card)
	end
	tern.ui.mount(mount, {
		ui = "board",
		slot = "overlay.panel", -- the bundle makes a layer of its own, as Tern closes a mount in `overlay.modal` at once
		model = actions.model(s),
		event = told,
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

tern.on("focus", function(ev, cx)
	focused = ev.pane
	local pane = cx.session:pane(ev.pane)
	local host = if pane and pane.block == LIST then host_with(cx, ev.pane) else nil
	if host then -- a block with a bundle gets no keys when its pane gets the focus: the bundle must take them
		cx.hosts:send(host.id, { op = "focus", pane = own_id(ev.pane) })
	end
end)

-- Tern tells of the new focus after this. A program that ends while he is elsewhere leaves him there.
tern.on("pane_closed", function(ev, cx)
	local place = places[ev.pane]
	places[ev.pane] = nil
	if not place or open or not (focused == ev.pane or focused == place.list) then
		return
	end
	go_back(cx, place)
	if s.sel ~= place.card then
		board.show(s, place.card)
	end
	show(cx)
end)

tern.command({
	id = "open",
	title = "Open or close the board",
	run = function(cx)
		if open then
			now = cx
			leave()
		else
			show(cx)
		end
	end,
})

-- From the list beside a program: shows a pane, or the card when this window can't.
tern.route.link(function(link, cx)
	local card, where = string.match(link.url, "^beads%-board:pane/([%w._-]+)/(.+)$")
	if not card then
		return nil
	end
	local why = show_pane(cx, where :: string)
	if why and not open then
		show(cx, card)
		s.note = why
		draw()
	end
	return { handled = true }
end)

-- From a badge in a reply of omp (base/ai/omp/extensions/card-badges.ts).
tern.route.link(function(link, cx)
	local card = string.match(link.url, "^beads%-board:show/([%w._-]+)$")
	if not card then
		return nil
	end
	if open then
		now = cx
		actions.visit(s, card)
		follow()
		draw()
	else
		show(cx, card)
	end
	return { handled = true }
end)
