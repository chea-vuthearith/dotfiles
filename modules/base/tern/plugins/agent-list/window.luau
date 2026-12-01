--!strict
-- Tern can't open the Agents widget from a key, so this opens its own list of the same agents
-- (cx.agents) as a block over the tab, and closes it on a second press (alt+w>shift+a in
-- base/tern.nix). The block runs in the host half, which can't focus panes: it asks for the
-- jump through a `tern-agent-list:` link, which the route below takes.

local SCHEME = "tern-agent-list:"

local open: number? = nil

local function is_open(cx: WindowCx): boolean
	if not open then
		return false
	end
	for _, p in cx.session:panes() do
		if p.pane == open then
			return true
		end
	end
	return false
end

tern.command({
	id = "toggle",
	title = "Agent list",
	run = function(cx)
		if is_open(cx) then
			cx.layout:close(open :: number)
			open = nil
			return
		end
		local rows = tern.json.array()
		for _, a in cx.agents:list() do
			if a.state ~= "exited" then
				table.insert(rows, {
					pane = a.pane,
					state = a.state,
					cwd = a.cwd,
					model = if type(a.model) == "string" then a.model else nil,
					last = if type(a.last_message) == "string" then a.last_message else nil,
				})
			end
		end
		if #rows == 0 then
			cx:toast("info", "No agents running")
			return
		end
		open = cx:new_block("agent-list.list", { tern.json.encode(rows) }, "glimpse", { focus = true })
	end,
})

tern.route.link(function(link, cx)
	if string.sub(link.url, 1, #SCHEME) ~= SCHEME then
		return nil
	end
	open = nil
	-- `tern focus` switches to the pane's session too
	tern.process.run({ "tern", "focus", string.sub(link.url, #SCHEME + 1) }, function() end)
	return { handled = true }
end)
