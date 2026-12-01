--!strict
-- Tern has no "last pane" action: remember the focused pane and its session on every focus
-- change, and jump back to the one before (bound to alt+w>shift+l in base/tern.nix).

type Spot = { session: number, pane: number }

local cur: Spot? = nil
local prev: Spot? = nil

local function record(cx: WindowCx, pane: number)
	local spot = { session = cx.sessions:current().id, pane = pane }
	if cur and cur.session == spot.session and cur.pane == spot.pane then
		return
	end
	prev = cur
	cur = spot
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

tern.command({
	id = "last",
	title = "Last pane",
	run = function(cx)
		local target = prev
		if not target then
			return
		end
		local ok, err = pcall(function()
			if cx.sessions:current().id ~= target.session then
				cx.sessions:switch(target.session)
			end
			cx.layout:focus(target.pane)
		end)
		if not ok then
			prev = nil
			cx:toast("warn", "Last pane", tostring(err))
		end
	end,
})
