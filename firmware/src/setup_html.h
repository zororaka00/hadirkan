#pragma once
#include <Arduino.h>

static const char SETUP_HTML[] PROGMEM = R"HTML(<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Hadirkan | Counter setup</title>
<style>body{font:16px system-ui;background:#f6f7f1;color:#133e38;margin:2em auto;max-width:420px;padding:0 18px}
input,button{box-sizing:border-box;width:100%;padding:12px;margin:6px 0 14px;border:1px solid #889b93;border-radius:10px;font:inherit}
button{color:white;background:#106850;font-weight:bold}small{display:block;margin-bottom:12px}
.chk{display:flex;align-items:center;gap:8px;margin:-4px 0 14px;font-size:.9rem}.chk input{width:auto;margin:0}
summary{cursor:pointer;font-weight:600;margin:14px 0}#status.ok{color:#106850}#status.err{color:#b93824}</style>
<header>HADIRKAN / DEVICE SETUP</header><h1>Connect your counter</h1>
<form action="/save" method="post" autocomplete="off">
<label>Workplace WiFi name<input name="ssid" required maxlength="32"></label>
<label>WiFi password<input name="password" type="password" minlength="8" maxlength="63" required></label>
<label class="chk"><input type="checkbox" id="show-pw"> Show WiFi password</label>
<details><summary>Static IP (optional)</summary><small>Use a fixed IP for your printed QR sticker or reserve the address on your router.</small>
<label>Static IP<input name="ip" placeholder="192.168.1.250"></label>
<label>Gateway<input name="gateway" placeholder="192.168.1.1"></label>
<label>Subnet mask<input name="subnet" value="255.255.255.0"></label>
<label>Primary DNS<input name="dns" value="8.8.8.8"></label></details>
<h3>Device credential</h3>
<small>Choose Copy Setup in Connect Counter. The server selects the branch automatically.</small>
<label>Paste setup<input type="password" id="bundle" maxlength="400" autocomplete="off"></label>
<small role="status" id="status"></small>
<details open id="manual"><summary>Enter credential separately</summary>
<label>Server URL<input name="server" type="url" required placeholder="https://attendance.example.com" autocapitalize="none"></label>
<label>Device code<input name="code" required maxlength="64" autocapitalize="none"></label>
<label>Secret key<input name="secret" type="password" required pattern="[a-fA-F0-9]{32}"></label></details>
<button>Save and restart</button></form>
<script>
const bundle=document.getElementById('bundle'), manual=document.getElementById('manual'), status=document.getElementById('status');
const showPw=document.getElementById('show-pw');
if(showPw) showPw.onchange=()=>{const pw=bundle.form.elements.password; if(pw) pw.type=showPw.checked?'text':'password';};
manual.open=false;
bundle.oninput=()=>{
  const fields=bundle.form.elements;
  const parts=bundle.value.trim().split('|');
  const ok=(parts.length===3 || (parts.length===4 && /^[a-z0-9-]{1,100}$/.test(parts[3]))) &&
      /^https:\/\/[A-Za-z0-9.:-]{1,192}$/.test(parts[0]) &&
      /^[A-Za-z0-9_-]{1,64}$/.test(parts[1]) && /^[a-fA-F0-9]{32}$/.test(parts[2]);
  fields.server.value=ok?parts[0]:'';
  fields.code.value=ok?parts[1]:'';
  fields.secret.value=ok?parts[2]:'';
  manual.open=!ok;
  const branch=parts[3]?'Branch '+parts[3]+' · ':'';
  status.className=ok?'ok':'err';
  status.textContent=ok?branch+parts[1]+' on '+parts[0]:'Paste the full setup or fill in each field below.';
  bundle.value='';
};
manual.addEventListener('invalid',()=>{manual.open=true},true);
</script></html>)HTML";
