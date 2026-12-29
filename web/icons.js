const paths = {
  camera: '<path d="M3 7h4l2-3h6l2 3h4a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1z"/><circle cx="12" cy="13" r="4"/>',
  tasks:
    '<rect x="4" y="4" width="16" height="18" rx="3"/><rect x="8" y="2" width="8" height="5" rx="2" fill="var(--clip,transparent)"/><path d="M8 12h8m-8 5h5"/>',
  records: '<path d="M5 22V2h10l5 5v15zM14 2v6h6M9 13h7m-7 4h5"/>',
  assistant:
    '<path d="m10 2 2.3 6.1L18 10l-5.7 2.1L10 18l-2.2-5.9L2 10l5.8-1.9L10 2Zm9 12 1.2 3 2.8 1-2.8 1.1L19 22l-1-2.9-3-1.1 3-1Z"/>',
  lock: '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V6a4 4 0 0 1 8 0v4"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
  people:
    '<circle cx="9" cy="8" r="3.5"/><path d="M2 20v-1a6 6 0 0 1 6-5h2a6 6 0 0 1 6 5v1m-1-15a3.5 3.5 0 0 1 0 6.5m2 3c2 .5 4 2.5 4 5.5"/>',
  book: '<path d="M12 6Q6 3 2 5v14q4-2 10 1 6-3 10-1V5q-4-2-10 1v14"/>',
  chat: '<path d="M5 18c-2-1-3-4-3-7a8 8 0 0 1 8-8h4a8 8 0 0 1 0 16h-3l-6 3zM8 9h8M8 13h5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  arrow: '<path d="M4 12h16m-7-7 7 7-7 7"/>',
  next: '<path d="m9 5 7 7-7 7"/>',
  back: '<path d="m15 5-7 7 7 7"/>',
  down: '<path d="m5 9 7 7 7-7"/>',
  up: '<path d="m5 15 7-7 7 7"/>',
  search: '<circle cx="10.5" cy="10.5" r="7"/><path d="m16 16 5 5"/>',
  close: '<path d="m6 6 12 12M6 18 18 6"/>',
  check: '<path d="m4 12 5 5L20 6"/>',
  done: '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
  date: '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v5m10-5v5M3 11h18M7 15h3m4 0h2"/>',
  case: '<path d="M9 3h6l1 3h2q2 0 2 2v11q0 2-2 2H6q-2 0-2-2V8q0-2 2-2h2zM8 6v2h8V6m-7 8 2 2 4-5"/>',
  folder: '<path d="M3 7V6q0-2 2-2h5l2 3h7q2 0 2 2v9q0 2-2 2H5q-2 0-2-2zm0 3h18"/>',
  file: '<path d="M6 2h8l5 5v13a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zm7 1v5h5M8 12h7m-7 4h5"/>',
  bell: '<path d="M5 10a7 7 0 0 1 14 0v4l2 3H3l2-3zm5 10a3 3 0 0 0 4 0"/>',
  upload: '<path d="M12 16V3m-6 6 6-6 6 6M4 15v4q0 2 2 2h12q2 0 2-2v-4"/>',
  download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v3q0 2 2 2h12q2 0 2-2v-3"/>',
  paperclip: '<path d="m20 11-9 9A6 6 0 0 1 3 12l9-9a4 4 0 1 1 6 6l-9 9a2 2 0 1 1-3-3l8-8"/>',
  send: '<path d="m3 3 18 9-18 9 3-9zm3 9h15"/>',
  activity: '<path d="M2 12h5l3-9 4 18 3-9h5"/>',
  exit: '<path d="M10 4H5q-2 0-2 2v12q0 2 2 2h5m-1-8h12m-5-5 5 5-5 5"/>',
  mask: '<rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V7a4 4 0 1 1 8 0v3m-4 4v3"/>',
  refresh: '<path d="M21 5v6h-6m5-1a8.5 8.5 0 1 0 0 6"/>',
  chart: '<path d="M4 4v16h17M9 16v-5m5 5V5m5 11V8"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-1a8 6 0 0 1 16 0v1"/>',
  edit: '<path d="M4 15 16 3q1-1 2 0l3 3q1 1 0 2L9 20l-6 1zm10-10 5 5"/>',
  menu: '<path d="M3 6h18M3 12h18M3 18h18"/>',
  qr: '<path d="M3 3h7v7H3zm11 0h7v7h-7zM3 14h7v7H3zm11 0h3v3h4v4m-7-2v2m6-7h1"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v.5"/>',
  warning: '<path d="M10 4 2 18q-1 2 2 2h16q3 0 2-2L14 4q-2-3-4 0zm2 5v4m0 3v.5"/>',
  pulse: '<path d="m12 2 2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5z"/>',
  layers: '<path d="M2 8 12 3l10 5-10 5zm0 4 10 5 10-5M2 16l10 5 10-5"/>',
  phone: '<rect x="6" y="2" width="12" height="20" rx="3"/><path d="M10 18h4"/>',
}
export const icon = (name, size = 18) =>
  '<svg class="icon" width="' +
  size +
  '" height="' +
  size +
  '" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' +
  paths[name] +
  '</svg>'
