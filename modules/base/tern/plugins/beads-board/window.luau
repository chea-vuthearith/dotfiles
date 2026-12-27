--!strict
-- Opens the board in a tab, or jumps to it when it is open, also in another session (alt+w>b in base/tern.nix), and
-- opens panes for the board, which only a window can do.
local programs = require("./dispatch")

local BLOCK = "beads-board.board"
local HOST_IDS = 2 ^ 46 -- a pane of a remote host has its id there plus a multiple of this

local editors: { [number]: number } = {} -- pane of an editor -> pane of its board

local function show(cx: WindowCx, pane: PaneInfo)
	for _, tab in cx.session:tabs() do
		if tab.id == pane.tab and tab.session ~= cx.sessions:current().id then
			cx.sessions:switch(tab.session)
		end
	end
	cx.layout:focus(pane.pane)
end

-- `card`: the one to open on it.
local function open_board(cx: WindowCx, card: string?): boolean
	for _, pane in cx.session:panes() do
		if pane.block == BLOCK and not pane.parked then
			show(cx, pane)
			for _, host in cx.hosts:list() do
				if card and table.find(host.panes, pane.pane) then
					cx.hosts:send(host.id, { show = card, pane = pane.pane % HOST_IDS }):next(function() end)
				end
			end
			return true
		end
	end
	if not cx:new_block(BLOCK, if card then { card } else nil, "tab") then
		cx:toast("error", "This machine has no board")
		return false
	end
	return true
end

tern.command({
	id = "open",
	title = "Open the board",
	run = function(cx)
		local from = cx.session:pane(cx.session:focused() or 0)
		if not open_board(cx) then
			return
		end
		if from and from.block ~= BLOCK then
			-- for a new idea; a host without an answer changes nothing
			cx.hosts:send(nil, { here = from.cwd }):next(function() end)
		end
	end,
})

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

-- `where`: HOST:PANE, with `here` for the host of the board.
local function find_pane(cx: WindowCx, board: number, where: string): PaneInfo?
	local name, id = string.match(where, "^(.*):(%d+)$")
	for _, host in cx.hosts:list() do
		if host.name == name or (name == "here" and table.find(host.panes, board)) then
			for _, pane in host.panes do
				if pane % HOST_IDS == tonumber(id) then
					return cx.session:pane(pane)
				end
			end
		end
	end
	return nil
end

tern.route.link(function(link, cx)
	local what, card, where = string.match(link.url, "^beads%-board:(%l+)/([%w._-]+)/?(.*)$")
	if what == "show" and card then -- from a badge in a reply of omp (base/ai/omp/extensions/card-badges.ts)
		open_board(cx, card)
		return { handled = true }
	end
	local board = cx.session:pane(link.pane)
	if not what or not card or not where or not board or board.block ~= BLOCK then -- also refuses such a link in a terminal
		return nil
	end
	local open = if where ~= "" then find_pane(cx, link.pane, where) else nil
	if open then
		show(cx, open)
	elseif what == "planner" then
		cx:toast("info", "Its planner is in a pane this window does not have", where)
	elseif what == "edit" or what == "diff" then
		local pane = cx.layout:split(link.pane, "right", { command = command({ programs.dispatch, what, card }) })
		if pane then
			editors[pane] = link.pane
		end
	elseif what == "plan" or what == "pair" then
		local argv = table.clone(programs[what])
		table.insert(argv, card)
		cx.layout:split(link.pane, "right", { command = command(argv) })
	end
	return { handled = true }
end)

tern.on("pane_closed", function(ev, cx)
	local board = editors[ev.pane]
	editors[ev.pane] = nil
	if board and cx.session:pane(board) then
		cx.layout:focus(board)
	end
end)
