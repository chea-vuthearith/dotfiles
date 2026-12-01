--!strict
-- Tern has no half-page scroll and plugins can't read a pane's height: repeat the line scroll
-- a fixed number of times (bound to ctrl+alt+u/d in base/tern.nix).

local LINES = 15

local function scroll(action: string)
	return function(cx: WindowCx)
		for _ = 1, LINES do
			cx:command(action)
		end
	end
end

tern.command({ id = "up", title = "Scroll half a page up", run = scroll("scroll_line_up") })
tern.command({ id = "down", title = "Scroll half a page down", run = scroll("scroll_line_down") })
