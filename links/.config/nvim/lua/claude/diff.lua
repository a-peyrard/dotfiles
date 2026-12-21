-- View-only diff of a file vs Claude's proposed content (nvc --diff / --close-diff).
-- Opens in its own tab so the user's layout and session are untouched.
local M = {}

function M.show(file, proposed_file)
  M.close()

  vim.cmd.tabnew(vim.fn.fnameescape(file))
  vim.t.nvc_diff_proposed = proposed_file
  vim.cmd("vertical diffsplit " .. vim.fn.fnameescape(proposed_file))

  local proposed_buf = vim.api.nvim_get_current_buf()
  vim.bo[proposed_buf].buftype = "nofile"
  vim.bo[proposed_buf].bufhidden = "wipe"
  vim.api.nvim_buf_set_name(proposed_buf, file .. " (proposed)")
  vim.bo[proposed_buf].filetype = vim.filetype.match({ filename = file }) or ""

  for _, win in ipairs(vim.api.nvim_tabpage_list_wins(0)) do
    vim.wo[win].foldlevel = 99
  end
  vim.cmd.wincmd("p")
  return "Showing diff for " .. file
end

function M.close()
  for _, tab in ipairs(vim.api.nvim_list_tabpages()) do
    local ok, proposed = pcall(vim.api.nvim_tabpage_get_var, tab, "nvc_diff_proposed")
    if ok then
      pcall(vim.cmd.tabclose, vim.api.nvim_tabpage_get_number(tab))
      os.remove(proposed)
      return "Closed diff view"
    end
  end
  return "No diff view open"
end

return M
