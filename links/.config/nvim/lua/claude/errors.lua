-- Recent errors/warnings for Claude (nvc errors).
-- Startup errors land in Snacks.notifier history (noice only takes over vim.notify on
-- VeryLazy); later ones in noice history. Both are collected, plus :messages.
local M = {}

local function snacks_lines()
  local ok, snacks = pcall(require, "snacks")
  if not ok or not snacks.notifier then return {} end
  local out = {}
  for _, n in ipairs(snacks.notifier.get_history()) do
    if n.level == "error" or n.level == "warn" then
      local title = (n.title or "") ~= "" and (n.title .. ": ") or ""
      table.insert(out, "[" .. n.level:upper() .. "] " .. title .. n.msg)
    end
  end
  return out
end

local function noice_lines()
  local ok, manager = pcall(require, "noice.message.manager")
  if not ok then return {} end
  local out = {}
  for _, level in ipairs({ "error", "warning" }) do
    for _, m in ipairs(manager.get({ [level] = true }, { history = true, sort = true })) do
      table.insert(out, m:content())
    end
  end
  return out
end

function M.collect()
  local sections = {
    { "Startup notifications (Snacks)", snacks_lines() },
    { "Noice", noice_lines() },
    { "Messages", vim.split(vim.fn.execute("messages"), "\n", { trimempty = true }) },
  }

  local out = {}
  for _, section in ipairs(sections) do
    if #section[2] > 0 then
      table.insert(out, "## " .. section[1])
      vim.list_extend(out, section[2])
    end
  end

  -- v:errmsg also keeps errors raised under :silent! (e.g. E31 from the markdown ftplugin's
  -- `sil! nunmap` undo, which runs again when lazy re-fires FileType): when nothing above
  -- showed it, say so, so it doesn't read as a live error
  local errmsg, shown = vim.v.errmsg, false
  for _, section in ipairs(sections) do
    for _, line in ipairs(section[2]) do
      if errmsg ~= "" and line:find(errmsg, 1, true) then shown = true end
    end
  end
  local note = (errmsg ~= "" and not shown) and " (silenced: no message showed it)" or ""
  table.insert(out, "v:errmsg=" .. errmsg .. note)
  return table.concat(out, "\n")
end

return M
