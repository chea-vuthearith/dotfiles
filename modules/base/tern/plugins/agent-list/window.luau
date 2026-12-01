--!strict
-- Tern can't open the Agents widget from a key and plugins can't add a tab to its search, so
-- this lists the same agents (cx.agents) in Tern's picker: type to filter, arrows to move, enter
-- jumps, esc closes (alt+s in base/tern.nix).

local LABEL = { working = "working", waiting_input = "waiting on you", idle = "idle" }
local ICON = { working = "sparkle", waiting_input = "bell", idle = "circle" }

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
					icon = ICON[a.state] or "circle",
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
			:next(function(item)
				if item then
					-- `tern focus` switches to the pane's session too
					tern.process.run({ "tern", "focus", tostring(item.pane) }, function() end)
				end
			end)
	end,
})
