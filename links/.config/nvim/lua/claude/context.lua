-- Editor context for Claude (nvc diagnostics / nvc buffers, called over --remote-expr).
local M = {}

local severities = { "ERROR", "WARN", "INFO", "HINT" }

-- Path relative to its repo root (.hg, else .git), else absolute
local function display_path(name)
  local root = vim.fs.root(name, ".hg") or vim.fs.root(name, ".git")
  return root and name:sub(#root + 2) or name
end

--- Diagnostics of all buffers, or of one file: "path:line: SEVERITY: message [source]"
--- @param file string? absolute path ("" = all buffers)
function M.diagnostics(file)
  local diags
  if file and file ~= "" then
    local bufnr = vim.fn.bufnr(file)
    diags = bufnr == -1 and {} or vim.diagnostic.get(bufnr)
  else
    diags = vim.diagnostic.get()
  end

  local lines = {}
  for _, d in ipairs(diags) do
    local src = d.source and (" [" .. d.source .. "]") or ""
    table.insert(lines, string.format("%s:%d: %s: %s%s", display_path(vim.api.nvim_buf_get_name(d.bufnr)),
      d.lnum + 1, severities[d.severity] or "?", d.message, src))
  end
  return #lines > 0 and table.concat(lines, "\n") or "No diagnostics"
end

--- Listed file buffers: "path (filetype) [not loaded, modified, active]"
function M.buffers()
  local current = vim.api.nvim_get_current_buf()
  local lines = {}
  for _, bufnr in ipairs(vim.api.nvim_list_bufs()) do
    local name = vim.api.nvim_buf_get_name(bufnr)
    if vim.bo[bufnr].buflisted and name ~= "" then
      local loaded = vim.api.nvim_buf_is_loaded(bufnr)
      local flags = {}
      if not loaded then table.insert(flags, "not loaded") end
      if vim.bo[bufnr].modified then table.insert(flags, "modified") end
      if bufnr == current then table.insert(flags, "active") end

      -- A buffer that isn't loaded (light review's bufadd) has no filetype yet: its name gives it
      local ft = loaded and vim.bo[bufnr].filetype or (vim.filetype.match({ filename = name }) or "")
      table.insert(lines, display_path(name)
        .. (ft ~= "" and (" (" .. ft .. ")") or "")
        .. (#flags > 0 and (" [" .. table.concat(flags, ", ") .. "]") or ""))
    end
  end
  return #lines > 0 and table.concat(lines, "\n") or "No open buffers"
end

return M
