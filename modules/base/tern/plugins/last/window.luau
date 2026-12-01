--!strict
-- Tern has no pane history: keep a vim-style jumplist of focused panes (with their sessions).
-- `back`/`forward` walk it like vim's ctrl+o/ctrl+i, `last` toggles to the previous pane
-- (alt+w>ctrl+o, alt+w>ctrl+i and alt+w>shift+l in base/tern.nix).

type Spot = { session: number, pane: number }

local MAX = 100

local list: { Spot } = {}
local pos = 0 -- index of the current spot in `list`
local walking = false -- a focus change we caused: don't record it as a new jump

local function same(a: Spot?, b: Spot?): boolean
	return a ~= nil and b ~= nil and a.session == b.session and a.pane == b.pane
end

local function record(cx: WindowCx, pane: number)
	if walking then
		return
	end
	local spot = { session = cx.sessions:current().id, pane = pane }
	if same(list[pos], spot) then
		return
	end
	-- like vim: a new jump drops the forward history
	for i = #list, pos + 1, -1 do
		table.remove(list, i)
	end
	table.insert(list, spot)
	if #list > MAX then
		table.remove(list, 1)
	end
	pos = #list
end

-- Focuses `spot`, switching session when needed; false when its pane is gone.
local function go(cx: WindowCx, spot: Spot): boolean
	walking = true
	local ok = pcall(function()
		if cx.sessions:current().id ~= spot.session then
			cx.sessions:switch(spot.session)
		end
		cx.layout:focus(spot.pane)
	end)
	walking = false
	return ok
end

-- Moves `step` through the list, dropping dead panes on the way.
local function walk(cx: WindowCx, step: number)
	local i = pos + step
	while list[i] do
		if go(cx, list[i]) then
			pos = i
			return
		end
		table.remove(list, i)
		if step < 0 then
			pos -= 1
			i -= 1
		end
		-- moving forward, the next entry slid into `i`
	end
end

tern.on("window_start", function(cx: WindowCx)
	local pane = cx.session:focused()
	if pane then
		record(cx, pane)
	end
end)

tern.on("focus", function(ev: FocusEvent, cx: WindowCx)
	record(cx, ev.pane)
end)

tern.command({ id = "back", title = "Pane jumplist: back", run = function(cx) walk(cx, -1) end })
tern.command({ id = "forward", title = "Pane jumplist: forward", run = function(cx) walk(cx, 1) end })

tern.command({
	id = "last",
	title = "Last pane",
	run = function(cx)
		local prev = list[pos - 1]
		if prev and go(cx, prev) then
			record(cx, prev.pane)
		end
	end,
})
