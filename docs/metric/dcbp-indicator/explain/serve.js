const http = require('http');
const fs = require('fs');
const path = require('path');
const file = path.resolve(__dirname, '..', '动量指标通俗讲解.html');
http.createServer(function (req, res) {
  res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' });
  fs.createReadStream(file).pipe(res);
}).listen(8765, '127.0.0.1', function () { console.log('serving on 8765'); });
