// Do not persist credentials, HTML from an authenticated view or API responses.
self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()))
self.addEventListener('fetch', event => {
  if (event.request.mode !== 'navigate' || new URL(event.request.url).pathname !== '/phone') return
  event.respondWith(fetch(event.request).catch(() => new Response(
    '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Halo 离线</title><body style="font:18px/1.6 system-ui;background:#123b35;color:white;padding:9vw"><h1>Halo</h1><h2>电脑暂时离线</h2><p>没有发送或排队任何操作。请检查家庭网络和电脑端 HTTPS 入口。需要紧急停止时，使用电脑托盘。</p><a style="color:#b6ffdc" href="/phone">重新连接</a></body></html>',
    {headers: {'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}})))
})
