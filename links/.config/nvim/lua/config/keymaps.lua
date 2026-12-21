-- General keybindings (not plugin-specific)

-- Exit insert mode with jk
vim.keymap.set('i', 'jk', '<Esc>', { desc = 'Exit insert mode' })

-- Clear search highlighting
vim.keymap.set('n', '<leader>/', '<cmd>nohlsearch<cr>', { desc = 'Clear search highlight' })

-- ZQ asks before discarding unsaved changes (built in, it is :q! and drops them silently)
vim.keymap.set('n', 'ZQ', '<cmd>confirm quit<cr>', { desc = 'Quit, asking before discarding changes' })

-- Copy file path to clipboard
vim.keymap.set('n', '<leader>yf', function()
  local path = vim.fn.expand('%:p')
  vim.fn.setreg('+', path)
  vim.notify(path, vim.log.levels.INFO)
end, { desc = 'Copy absolute file path' })