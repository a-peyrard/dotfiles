-- Follow the markdown link (or bare path) under the cursor: a file opens in this window, relative
-- to the buffer's folder; a URL goes to vim.ui.open. TODO cards point at fuller docs, and this
-- spares copying a path into :e (Augustin, 2026-12-04). Attached by after/ftplugin/markdown.lua.
local M = {}

-- The target of the [text](target) whose span holds the cursor's byte column, if any
local function link_at(line, col)
  local from = 1
  while true do
    local s, e, target = line:find("%[[^%]]*%]%(([^)%s]+)[^)]*%)", from)
    if not s then return nil end
    if col + 1 >= s and col + 1 <= e then return target end
    from = e + 1
  end
end

-- An absolute path for target: its #anchor dropped, ~ expanded, relative to buf's folder
local function resolve(target, buf)
  target = vim.fn.expand((target:gsub("#.*$", "")))
  if target == "" then return nil end
  if not target:match("^/") then
    target = vim.fs.joinpath(vim.fs.dirname(vim.api.nvim_buf_get_name(buf)), target)
  end
  return vim.fs.normalize(target)
end

-- Follows the link or path under the cursor; false when there's none (the key keeps its meaning)
function M.follow()
  local col = vim.api.nvim_win_get_cursor(0)[2]
  local target = link_at(vim.api.nvim_get_current_line(), col)
  local in_link = target ~= nil
  target = target or vim.fn.expand("<cfile>")

  if target:match("^https?://") then
    vim.ui.open(target)
    return true
  end

  local path = target ~= "" and resolve(target, 0) or nil
  if path and vim.uv.fs_stat(path) then
    vim.cmd.edit(vim.fn.fnameescape(path))
    return true
  end
  if in_link then
    vim.notify("No such file: " .. (path or target), vim.log.levels.WARN)
    return true
  end

  return false
end

function M.attach(buf)
  vim.keymap.set("n", "<CR>", function()
    if not M.follow() then vim.api.nvim_feedkeys(vim.keycode("<CR>"), "n", false) end
  end, { buffer = buf, desc = "Open the link or path under the cursor" })

  vim.keymap.set("n", "<2-LeftMouse>", function()
    local mouse = vim.fn.getmousepos()
    if mouse.winid ~= 0 and mouse.line > 0 then
      vim.api.nvim_set_current_win(mouse.winid)
      vim.api.nvim_win_set_cursor(mouse.winid, { mouse.line, math.max(mouse.column - 1, 0) })
    end
    if not M.follow() then vim.api.nvim_feedkeys(vim.keycode("<2-LeftMouse>"), "n", false) end
  end, { buffer = buf, desc = "Open the link or path under the mouse" })
end

return M
