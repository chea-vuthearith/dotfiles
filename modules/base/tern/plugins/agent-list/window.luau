--!strict
-- Tern can't open the Agents widget from a key and plugins can't add a tab to its search, so
-- this lists the same agents (cx.agents) in Tern's picker: type to filter, arrows to move, enter
-- jumps, esc closes (alt+s in base/tern.nix).

local LABEL = { working = "Working", waiting_input = "Waiting on you", idle = "Idle" }
local ICON = { working = "activity", waiting_input = "bell", idle = "moon" }

local function base(path: string): string
	return string.match(path, "([^/]+)/*$") or path
end

local function str(v: any): string?
	return if type(v) == "string" then v else nil
end

tern.command({
	id = "open",
	title = "Agent list",
	run = function(cx)
		local here = cx.session:focused()
		local items = {}
		for _, a in cx.agents:list() do
			if a.state ~= "exited" then
				local last = string.gsub(string.sub(str(a.last_message) or "", 1, 120), "%s+", " ")
				table.insert(items, {
					label = base(a.cwd) .. (if str(a.model) then "  " .. a.model else ""),
					detail = last,
					group = LABEL[a.state] or a.state,
					icon = ICON[a.state] or "agent",
					current = a.pane == here,
					pane = a.pane,
				})
			end
		end
		if #items == 0 then
			cx:toast("info", "No agents running")
			return
		end
		-- waiting first, then working, then idle, as the picker groups consecutive rows
		local order = { waiting_input = 1, working = 2, idle = 3 }
		local rank = {}
		for k, v in LABEL do
			rank[v] = order[k]
		end
		table.sort(items, function(x, y)
			return (rank[x.group] or 9) < (rank[y.group] or 9)
		end)
		cx:pick({ items = items, placeholder = "Agents", icon = "sparkle", action = "jump" })
			:next(function(item, _err, cx2)
				if not item then
					return
				end
				-- `tern focus` reaches only the local daemon; agents on attached hosts need the
				-- window's own switch: the pane's tab names its session
				local c = cx2 or cx
				for _, t in c.session:tabs() do
					for _, p in c.session:panes() do
						if p.pane == item.pane and p.tab == t.id then
							if c.sessions:current().id ~= t.session then
								c.sessions:switch(t.session)
							end
						end
					end
				end
				c.layout:focus(item.pane)
			end)
	end,
})
