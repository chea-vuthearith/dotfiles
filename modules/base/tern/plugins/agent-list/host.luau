--!strict
-- The list block: rows come from the window half as JSON in args[1].

type Row = { pane: number, state: string, cwd: string, model: string?, last: string? }
type State = { rows: { Row }, sel: number }

local ui = tern.ui

local ICON = { working = "sparkle", waiting_input = "bell", idle = "circle" }
local TONE = { working = "accent", waiting_input = "warn", idle = "muted" }

local function base(path: string): string
	return string.match(path, "([^/]+)/*$") or path
end

local list: BlockDef<State> = {
	init = function(_cx, args, _saved)
		local rows = if args[1] then tern.json.decode(args[1]) else {}
		return { rows = rows, sel = 1 }
	end,
	title = function()
		return "Agents"
	end,
	view = function(state)
		local items = {}
		for i, r in state.rows do
			local last = r.last and string.gsub(string.sub(r.last, 1, 120), "%s+", " ") or ""
			items[i] = {
				label = ui.span((if i == state.sel then "▶ " else "  ") .. base(r.cwd), if i == state.sel then "strong" else nil),
				detail = ui.span(last, "muted"),
				value = ui.span(r.model or "", "muted"),
				icon = ICON[r.state] or "circle",
				tone = if i == state.sel then "accent" else TONE[r.state],
			}
		end
		return {
			main = ui.col({
				ui.list(items),
				ui.text({ ui.span("j/k move · enter jump · q close", "muted") }),
			}),
		}
	end,
	key = function(state, key, cx)
		local n = key.name
		if n == "j" or n == "down" then
			state.sel = math.min(state.sel + 1, #state.rows)
		elseif n == "k" or n == "up" then
			state.sel = math.max(state.sel - 1, 1)
		elseif n == "enter" then
			local r = state.rows[state.sel]
			if r then
				cx:open("tern-agent-list:" .. tostring(r.pane))
			end
			cx:exit(0)
		elseif n == "q" or n == "escape" then
			cx:exit(0)
		else
			return false
		end
		return true
	end,
}

tern.block.define("list", list)
