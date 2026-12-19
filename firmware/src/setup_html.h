#pragma once
#include <Arduino.h>

static const char SETUP_HTML[] PROGMEM = R"HTML(<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Hadirkan | Counter setup</title>
<style>body{font:16px system-ui;background:#f6f7f1;color:#133e38;margin:2em auto;max-width:420px;padding:0 18px}
input,button{box-sizing:border-box;width:100%;padding:12px;margin:6px 0 14px;border:1px solid #cbdbd4;border-radius:10px;font:inherit}
button{color:white;background:#106850;font-weight:bold}small{display:block;margin-bottom:12px}</style>
<header>HADIRKAN / DEVICE SETUP</header><h1>Connect your counter</h1>
<form action="/save" method="post" autocomplete="off">
<label>Shop Wi-Fi name<input name="ssid" required maxlength="32"></label>
<label>Wi-Fi password<input name="password" type="password" minlength="8" maxlength="63" required></label>
<h3>Local address</h3><small>Use a fixed IP for printed stickers. Leave it blank to use DHCP.</small>
<label>Static IP<input name="ip" placeholder="192.168.1.250"></label>
<label>Gateway<input name="gateway" placeholder="192.168.1.1"></label>
<label>Subnet mask<input name="subnet" value="255.255.255.0"></label>
<label>Primary DNS<input name="dns" value="8.8.8.8"></label>
<h3>Device credentials</h3>
<label>Server URL<input name="server" type="url" required placeholder="https://attendance.example.com"></label>
<label>Device code<input name="code" required maxlength="64"></label>
<label>Secret key<input name="secret" type="password" required pattern="[a-fA-F0-9]{32}"></label>
<button>Save and restart</button></form></html>)HTML";
