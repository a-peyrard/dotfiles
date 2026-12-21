return {
  "folke/noice.nvim",
  event = "VeryLazy",
  dependencies = {
    "MunifTanjim/nui.nvim",
    -- nvim-notify removed - using snacks.notifier instead
  },
  keys = {
    { "<leader>snl", "<cmd>Noice last<cr>", desc = "Noice Last Message" },
    { "<leader>sna", "<cmd>Noice all<cr>", desc = "Noice All" },
  },
  opts = {
    cmdline = {
      view = "cmdline_popup", -- floating cmdline at top
    },
    -- Route notifications to snacks.notifier instead of nvim-notify
    routes = {
      {
        filter = { event = "notify" },
        view = "notify",
      },
    },
    -- Use snacks.notifier as the notify backend
    notify = {
      enabled = true,
      view = "notify",
    },
    -- Render LSP markdown (hover, signature, cmp docs) with Noice's formatter
    lsp = {
      -- Keep nvim's window/showMessage handler: noice's sets it to nil in this version
      -- (assigns the undefined M._on_message), which breaks the rust-analyzer config
      message = { enabled = false },
      override = {
        ["vim.lsp.util.convert_input_to_markdown_lines"] = true,
        ["vim.lsp.util.stylize_markdown"] = true,
        ["cmp.entry.get_documentation"] = true,
      },
    },
    presets = {
      bottom_search = false, -- use floating window for search too
      command_palette = true, -- cmdline and popupmenu together
      long_message_to_split = true, -- long messages go to split
      lsp_doc_border = true, -- add border to hover docs (matches your config)
    },
  },
}
