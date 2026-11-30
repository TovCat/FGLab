"""Approved SVG paths for the server navigation."""
SHAPES = {'server_queue': '<path d="M4 5h16v14H4zM8 9h8M8 12h8M8 15h5"/>', 'server_history': '<path d="M3 11a9 9 0 1 1 2 6m-2-2v-4h4m5-4v5l3 2"/>', 'server_cpu': '<path d="M7 7h10v10H7zm3 3h4v4h-4zM9 3v4m6-4v4M9 17v4m6-4v4M3 9h4m-4 6h4m10-6h4m-4 6h4"/>', 'server_pulse': '<path d="M3 12h4l2-6 4 12 2-6h6"/>'}

SHAPES.update(server_mark='<path d="M12 2l8.6 5v10L12 22l-8.6-5V7zM8 12h8m-4-4v8"/>',
              server_minimize='<path d="M5 16h14"/>',
              server_power='<path d="M12 2v10M7 5.5a8 8 0 1 0 10 0"/>')
