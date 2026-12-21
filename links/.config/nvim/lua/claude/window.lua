-- The window nvc opens and highlights files in: the current one, unless it floats (a popup such
-- as <leader>cc's prompt, maybe being typed in); then the tab's last normal window, the focus left
-- in the popup (Augustin, 2026-12-11: an agent's highlight replaced his popup's prompt buffer,
-- and with it the popup's close keys).
-- Called via: require("claude.window").edit(file, line) (nvc <file>[:<line>])
--             require("claude.window").call(fn) (claude/highlight.lua)

local M = {}

local function is_float(win)
  return vim.api.nvim_win_get_config(win).relative ~= ""
end

--- The window to edit in: the current one if it doesn't float, else the last one accessed (where
--- CTRL-W p goes) if it doesn't float either, else the tab's first normal window
function M.target()
  local current = vim.api.nvim_get_current_win()
  if not is_float(current) then return current end
  local previous = vim.fn.win_getid(vim.fn.winnr("#"))
  if previous ~= 0 and not is_float(previous) then return previous end
  for _, win in ipairs(vim.api.nvim_tabpage_list_wins(0)) do
    if not is_float(win) then return win end
  end
  return current
end

--- Run fn with the target window as the current one, the focus left where it is
function M.call(fn)
  return vim.api.nvim_win_call(M.target(), fn)
end

--- Entry point for nvc <file>[:<line>]: open the file (a directory too) in the target window, at
--- the line if one is given ("" for none); the file already shown only moves to the line
--- @param file string absolute path
--- @param line string
function M.edit(file, line)
  M.call(function()
    if vim.fn.expand("%:p") ~= file then vim.cmd.edit(vim.fn.fnameescape(file)) end
    if line ~= "" then vim.cmd(line) end
  end)
  return "ok"
end

return M
