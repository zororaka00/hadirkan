import {createHmac, randomBytes} from 'node:crypto';
import {test, expect} from '@playwright/test';

function signedScanUrl(code, secret, windowNum) {
  const nonce = randomBytes(16).toString('hex');
  const buf = Buffer.alloc(8);
  buf.writeBigUInt64BE(BigInt(windowNum));
  const digest = createHmac('sha256', Buffer.from(secret, 'utf8')).update(buf).digest();
  const offset = digest[digest.length - 1] & 15;
  const token = String((digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).padStart(6, '0');
  const payload = `scan-v1\n${code}\n${windowNum}\n${nonce}\n${token}`;
  const sig = createHmac('sha256', Buffer.from(secret, 'utf8')).update(payload).digest('hex');
  return `/scan?d=${code}&w=${windowNum}&n=${nonce}&s=${sig}`;
}

test('branch, mobile navigation, credentials, history and expired session', async ({page,context}) => {
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('console', m => { if (/Content Security Policy/i.test(m.text())) errors.push(m.text()); });
  await page.goto('/admin/login');
  await page.locator('[name=email]').fill('admin@example.test');
  await page.locator('[name=password]').fill(process.env.SMOKE_PASSWORD);
  await page.locator('form button.primary').click();
  await expect(page.locator('h1')).toHaveText('Overview');
  await page.locator('nav').getByText('Branch',{exact:true}).click();
  await page.locator('[data-open=branch]').click();
  await page.locator('#branch [name=name]').fill('East Market');
  await page.locator('#branch [name=slug]').fill('east');
  await page.locator('#branch button.primary').click();
  await expect(page.locator('.page-heading')).toContainText('East Market');
  await page.locator('[data-branch-picker]').selectOption({label:'Main Street Branch'});
  await expect(page.locator('.page-heading')).toContainText('Main Street Branch');
  await page.setViewportSize({width:390,height:844});
  async function openMenu(label) {
    await page.locator('[data-nav-toggle]').click();
    await expect(page.locator('main')).toHaveAttribute('inert','');
    await page.locator('nav').getByText(label,{exact:true}).click();
    await expect(page.locator('main')).not.toHaveAttribute('inert','');
  }
  await openMenu('Device');
  await page.locator('[data-open=device]').first().click();
  await page.locator('#device [name=name]').fill('Front Desk, Floor 1');
  await page.locator('#device button.primary').click();
  await expect(page.locator('#credentials')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator('#credentials')).toBeVisible();
  await page.locator('#credentials [data-refresh]').click();
  await expect(page.locator('[data-row]')).toHaveCount(2);
  await openMenu('History');
  await expect(page.locator('h1')).toHaveText('Attendance History');
  const today = new Date();
  const from = new Date(today.getTime() - 86400000).toISOString().slice(0,10);
  await page.locator('[name=from]').fill(from);
  await page.getByRole('button',{name:'Apply'}).click();
  await page.locator('[data-photo]').click();
  await expect(page.locator('#preview img')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator('#preview')).not.toBeVisible();
  await page.locator('[data-checkout]').click();
  await page.locator('#correction [name=checkout]').fill(new Date(today.getTime()-3600000).toISOString().slice(0,16));
  await page.locator('#correction [name=reason]').fill('Verified shift end');
  await page.locator('#correction button.primary').click();
  await expect(page.locator('table')).toContainText('Verified shift end');
  await expect(page.locator('[data-checkout]')).toHaveCount(0);
  for (const label of ['History','Report','Audit Log','My Account','Employee','Setting','Overview']) {
    await openMenu(label);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),label).toBe(true);
  }
  await context.clearCookies();
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await expect(page).toHaveURL(/\/admin\/login/);
  await expect(page.locator('.shell')).toHaveCount(0);
  expect(errors).toEqual([]);
});

test('archive retains an existing assignment, profile and alert updates work', async ({page}) => {
  await page.goto('/admin/login');
  await page.locator('[name=email]').fill('admin@example.test');
  await page.locator('[name=password]').fill(process.env.SMOKE_PASSWORD);
  await page.locator('form button.primary').click();
  await expect(page.locator('h1')).toHaveText('Overview');
  const visit = label => page.locator('nav').getByText(label,{exact:true}).click();
  await visit('Branch');
  await page.locator('[data-open=branch]').click();
  await page.locator('#branch [name=name]').fill('West Market');
  await page.locator('#branch [name=slug]').fill('west');
  await page.locator('#branch button.primary').click();
  await expect(page.locator('.page-heading')).toContainText('West Market');
  await visit('Admin');
  await page.locator('[data-open=admin-account]:not([data-record])').first().click();
  const dialog = page.locator('#admin-account');
  await dialog.locator('[name=name]').fill('West Manager');
  await dialog.locator('[name=email]').fill('west@example.test');
  await dialog.locator('[name=password]').fill(process.env.SMOKE_PASSWORD);
  await dialog.locator('[name=confirm_password]').fill(process.env.SMOKE_PASSWORD);
  await dialog.getByRole('checkbox',{name:/West Market/}).check();
  await dialog.locator('button.primary').click();
  await expect(page.locator('table')).toContainText('West Manager');
  await visit('Branch');
  await page.locator('[data-archive][data-name="West Market"]').click();
  await page.locator('[data-confirm-ok]').click();
  await expect(page.locator('[data-restore]')).toBeVisible();
  await visit('Admin');
  await page.getByRole('button',{name:'Edit West Manager'}).click();
  await expect(dialog.locator('[data-archived-access] input')).toBeChecked();
  await dialog.locator('[name=name]').fill('West Supervisor');
  await dialog.locator('button.primary').click();
  await expect(page.locator('table')).toContainText('West Supervisor');
  await visit('Branch');
  await page.locator('[data-restore]').click();
  await page.locator('[data-confirm-ok]').click();
  await expect(page.locator('[data-archive][data-name="West Market"]')).toBeVisible();
  await visit('Admin');
  await expect(page.locator('[data-row]').filter({hasText:'West Supervisor'})).toContainText('West Market');
  await visit('My Account');
  await page.locator('[name=name]').fill('Test Owner');
  await page.locator('[name=current_password]').fill(process.env.SMOKE_PASSWORD);
  await page.getByRole('button',{name:'Save Profile'}).click();
  await expect(page.locator('.account-summary')).toContainText('Test Owner');
  await visit('Setting');
  await expect(page.locator('[name=selfie_required]')).not.toBeChecked();
  await expect(page.locator('[name=scan_expiry_minutes]')).toHaveValue('5');
  await expect(page.locator('[name=telegram_send_selfie]')).toBeDisabled();
  await expect(page.locator('main')).toContainText('Attendance selfie is currently off');
  await page.locator('[name=selfie_required]').check();
  await page.locator('[name=scan_expiry_minutes]').fill('7');
  await Promise.all([
    page.waitForEvent('load'),
    page.getByRole('button',{name:'Save Policy'}).click()
  ]);
  await expect(page.locator('[name=selfie_required]')).toBeChecked();
  await expect(page.locator('[name=scan_expiry_minutes]')).toHaveValue('7');
  await expect(page.locator('[name=telegram_send_selfie]')).toBeEnabled();
  await expect(page.locator('main')).not.toContainText('Attendance selfie is currently off');
  await page.locator('[name=selfie_required]').uncheck();
  await page.locator('[name=scan_expiry_minutes]').fill('5');
  await Promise.all([
    page.waitForEvent('load'),
    page.getByRole('button',{name:'Save Policy'}).click()
  ]);
  await expect(page.locator('[name=selfie_required]')).not.toBeChecked();
  await expect(page.locator('[name=scan_expiry_minutes]')).toHaveValue('5');
  await expect(page.locator('[name=telegram_send_selfie]')).toBeDisabled();
  await expect(page.locator('main')).toContainText('Attendance selfie is currently off');
  await page.locator('[name=telegram_bot_token]').fill('123:fake');
  await page.locator('[name=telegram_chat_id]').fill('123');
  await page.getByRole('button',{name:'Save Alert'}).click();
  await page.locator('[data-remove-token]').click();
  await page.locator('[data-confirm-ok]').click();
  await expect(page.locator('[data-remove-token]')).toHaveCount(0);
});

test('employee passkey setup, optional selfie attendance, access filters and passkey reset', async ({page, browser}) => {
  const errors = [];
  const watch = target => {
    target.on('pageerror', e => errors.push(e.message));
    target.on('console', m => { if (/Content Security Policy/i.test(m.text())) errors.push(m.text()); });
  };
  watch(page);
  await page.goto('/admin/login');
  await page.locator('[name=email]').fill('admin@example.test');
  await page.locator('[name=password]').fill(process.env.SMOKE_PASSWORD);
  await page.locator('form button.primary').click();
  await expect(page.locator('h1')).toHaveText('Overview');
  const visit = label => page.locator('nav').getByText(label,{exact:true}).click();

  await visit('Branch');
  await expect(page.locator('[data-row]').filter({hasText:'Main Street Branch'})).toContainText('No selfie');
  await expect(page.locator('[data-row]').filter({hasText:'Main Street Branch'})).toContainText('5 min scan');
  await page.locator('[data-table-filter=selfie]').selectOption('No selfie');
  await expect(page.locator('[data-row]:not([hidden])')).toContainText(['Main Street Branch']);
  await page.locator('[data-table-reset]').click();

  await visit('Employee');
  await page.locator('[data-open=employee]').first().click();
  const dlg = page.locator('#employee');
  await dlg.locator('[name=name]').fill('Rina Passkey');
  await dlg.locator('[name=phone]').fill('0812000111');
  await dlg.locator('[name=pin]').fill('246810');
  await expect(dlg.locator('[name=pin_login_allowed]')).not.toBeChecked();
  await Promise.all([page.waitForEvent('load'), dlg.locator('button.primary').click()]);

  await page.locator('[data-table-filter=access]').selectOption('Setup pending');
  await expect(page.locator('[data-row]:not([hidden])')).toContainText(['Rina Passkey']);
  await page.locator('[data-table-reset]').click();
  await page.locator('[data-table-search]').fill('setup pending');
  await expect(page.locator('[data-row]:not([hidden])')).toContainText(['Rina Passkey']);
  await page.locator('[data-table-reset]').click();

  const code = process.env.SMOKE_DEVICE_CODE;
  const secret = process.env.SMOKE_DEVICE_SECRET;
  const empContext = await browser.newContext({
    baseURL: process.env.SMOKE_URL,
    viewport: {width: 390, height: 844}
  });
  try {
    const empPage = await empContext.newPage();
    watch(empPage);
    const cdp = await empContext.newCDPSession(empPage);
    await cdp.send('WebAuthn.enable');
    await cdp.send('WebAuthn.addVirtualAuthenticator', {
      options: {
        protocol: 'ctap2',
        transport: 'internal',
        hasResidentKey: true,
        hasUserVerification: true,
        isUserVerified: true
      }
    });

    // 1. First scan: enroll passkey via PIN and clock in without camera (selfie_required=false).
    const firstWindow = Math.floor(Date.now() / 30000);
    await empPage.goto(signedScanUrl(code, secret, firstWindow));
    await expect(empPage).toHaveURL(/\/login$/);
    await expect(empPage.locator('#passkey')).toBeVisible();
    await expect(empPage.locator('#login-expiry')).toContainText(/[45]m \d\ds/);
    await empPage.locator('#pin-access summary').click();
    await empPage.locator('[name=phone]').fill('0812000111');
    await empPage.locator('[name=pin]').fill('246810');
    await empPage.getByRole('button',{name:/Continue with PIN/}).click();
    await expect(empPage.locator('#create-passkey')).toBeVisible();
    await expect(empPage.locator('#passkey-status')).toContainText('confirm attendance');
    await Promise.all([empPage.waitForURL(/\/attendance$/), empPage.locator('#create-passkey').click()]);
    await expect(empPage.locator('video')).toHaveCount(0);
    await empPage.locator('#snap').click();
    await expect(empPage.locator('#success h2')).toContainText('Clocked in');

    // Admin sees No selfie in Overview and Passkey access in Employee table.
    await visit('Overview');
    await expect(page.locator('[data-row]').filter({hasText:'Rina Passkey'})).toContainText('No selfie');
    await visit('Employee');
    const rinaRow = page.locator('[data-row]').filter({hasText:'Rina Passkey'});
    await expect(rinaRow).toContainText('Passkey');

    // 2. Second scan: 1-tap passkey login (no phone/PIN) and clock out.
    let secondWindow = Math.floor(Date.now() / 30000);
    if (secondWindow === firstWindow) {
      const rem = 30000 - (Date.now() % 30000);
      if (rem < 5000) {
        await empPage.waitForTimeout(rem + 250);
        secondWindow = Math.floor(Date.now() / 30000);
      } else {
        secondWindow = firstWindow - 1;
      }
    }
    await empPage.goto(signedScanUrl(code, secret, secondWindow));
    await expect(empPage).toHaveURL(/\/login$/);
    await Promise.all([empPage.waitForURL(/\/attendance$/), empPage.locator('#passkey').click()]);
    await expect(empPage.locator('#snap')).toContainText('Clock Out Now');
    await empPage.locator('#snap').click();
    await expect(empPage.locator('#success h2')).toContainText('Clocked out');
    await expect(empPage.locator('#next')).toHaveText('Done Today');

    // 3. Admin resets passkey with a new PIN; old passkey fails and new PIN re-enrolls.
    await rinaRow.getByRole('button',{name:'Edit / Access'}).click();
    await expect(dlg.locator('[name=reset_passkey]')).toBeVisible();
    await dlg.locator('[name=reset_passkey]').check();
    await dlg.locator('[name=pin]').fill('654321');
    await Promise.all([page.waitForEvent('load'), dlg.locator('button.primary').click()]);
    await expect(page.locator('[data-row]').filter({hasText:'Rina Passkey'})).toContainText('Setup pending');

    await empPage.goto(signedScanUrl(code, secret, Math.floor(Date.now() / 30000)));
    await empPage.locator('#passkey').click();
    await expect(empPage.locator('#passkey-status')).toContainText('Passkey not verified');

    await empPage.goto(signedScanUrl(code, secret, Math.floor(Date.now() / 30000)));
    await empPage.locator('#pin-access summary').click();
    await empPage.locator('[name=phone]').fill('0812000111');
    await empPage.locator('[name=pin]').fill('654321');
    await empPage.getByRole('button',{name:/Continue with PIN/}).click();
    await expect(empPage.locator('#create-passkey')).toBeVisible();
    await Promise.all([empPage.waitForURL(/\/attendance$/), empPage.locator('#create-passkey').click()]);
    await expect(empPage.locator('#next')).toHaveText('Done Today');
    await expect(empPage.locator('#complete')).toContainText('Attendance complete');
    await expect(empPage.locator('#capture')).toBeHidden();
  } finally {
    await empContext.close();
  }
  expect(errors).toEqual([]);
});

test('root scan page, early checkout lock, and super admin void shift with audit detail', async ({page, browser}) => {
  const errors = [];
  const watch = target => {
    target.on('pageerror', e => errors.push(e.message));
    target.on('console', m => { if (/Content Security Policy/i.test(m.text())) errors.push(m.text()); });
  };
  watch(page);

  // 1. Root page uses light logo variant and provides an Admin sign in link.
  await page.goto('/');
  await expect(page.locator('header img.brand-mark')).toHaveAttribute('src', /logo-mark\.png\?v=/);
  await page.getByRole('link', {name: 'Admin sign in'}).click();
  await expect(page).toHaveURL(/\/admin\/login$/);

  await page.locator('[name=email]').fill('admin@example.test');
  await page.locator('[name=password]').fill(process.env.SMOKE_PASSWORD);
  await page.locator('form button.primary').click();
  await expect(page.locator('h1')).toHaveText('Overview');
  const visit = label => page.locator('nav').getByText(label, {exact: true}).click();

  // 2. Create an 8-hour shift ending 6 hours from now (always future) and verify duration preview.
  const now = new Date();
  const fmt = d => String(d.getUTCHours()).padStart(2, '0') + ':' + String(d.getUTCMinutes()).padStart(2, '0');
  const startStr = fmt(new Date(now.getTime() - 2 * 3600000));
  const endStr = fmt(new Date(now.getTime() + 6 * 3600000));
  await visit('Setting');
  await page.locator('[data-open=shift]').first().click();
  const shiftDlg = page.locator('#shift');
  await shiftDlg.locator('[name=name]').fill('Active Lock Shift');
  await shiftDlg.locator('[name=start_time]').fill(startStr);
  await shiftDlg.locator('[name=end_time]').fill(endStr);
  await expect(shiftDlg.locator('[data-shift-duration]')).toContainText('Duration: 8h 00m');
  await Promise.all([page.waitForEvent('load'), shiftDlg.locator('button.primary').click()]);

  // 3. Create an employee on that shift with PIN sign in enabled for E2E verification.
  await visit('Employee');
  await page.locator('[data-open=employee]').first().click();
  const empDlg = page.locator('#employee');
  await empDlg.locator('[name=name]').fill('Budi Locked');
  await empDlg.locator('[name=phone]').fill('0812999888');
  await empDlg.locator('[name=shift_id]').selectOption({label: 'Active Lock Shift'});
  await empDlg.locator('[name=pin]').fill('112233');
  await empDlg.locator('[name=pin_login_allowed]').check();
  await Promise.all([page.waitForEvent('load'), empDlg.locator('button.primary').click()]);

  const code = process.env.SMOKE_DEVICE_CODE;
  const secret = process.env.SMOKE_DEVICE_SECRET;
  const empContext = await browser.newContext({
    baseURL: process.env.SMOKE_URL,
    viewport: {width: 390, height: 844}
  });
  try {
    const empPage = await empContext.newPage();
    watch(empPage);

    // Clock in cleanly.
    const w1 = Math.floor(Date.now() / 30000) - 1;
    await empPage.goto(signedScanUrl(code, secret, w1));
    await empPage.locator('#pin-access summary').click();
    await empPage.locator('[name=phone]').fill('0812999888');
    await empPage.locator('[name=pin]').fill('112233');
    await Promise.all([
      empPage.waitForURL(/\/attendance$/),
      empPage.getByRole('button', {name: /Continue with PIN/}).click()
    ]);
    await empPage.locator('#snap').click();
    await expect(empPage.locator('#success h2')).toContainText('Clocked in');
    await expect(empPage.locator('#shift')).toBeVisible();

    // Rescan immediately before scheduled end -> self clock out is locked!
    const w2 = Math.floor(Date.now() / 30000);
    await empPage.goto(signedScanUrl(code, secret, w2));
    await expect(empPage).toHaveURL(/\/attendance$/);
    await expect(empPage.locator('#shift')).toBeVisible();
    await expect(empPage.locator('#shift-note')).toContainText('Clock out opens when your shift ends');
    await expect(empPage.locator('#capture')).toBeHidden();

    // 4. Super Admin voids the shift with a reason and verifies Audit Log displays readable detail.
    await visit('History');
    await page.locator('select[name=employee]').selectOption({label: 'Budi Locked · 0812999888'});
    await page.getByRole('button', {name: 'Apply'}).click();
    await page.locator('[data-void]').first().click();
    const voidDlg = page.locator('#void-shift');
    await expect(voidDlg).toBeVisible();
    await voidDlg.locator('[name=reason]').fill('Accidental counter test scan');
    await Promise.all([page.waitForEvent('load'), voidDlg.locator('button.danger-solid').click()]);
    await expect(page.locator('table')).toContainText('No matching attendance');

    await visit('Audit Log');
    await page.locator('input[name=search]').fill('Accidental counter test scan');
    await page.getByRole('button', {name: 'Apply'}).click();
    await expect(page.locator('table')).toContainText('Budi Locked');
    await expect(page.locator('table')).toContainText('Accidental counter test scan');

    // 5. After voiding, employee can clock in again for today.
    await empPage.goto(signedScanUrl(code, secret, Math.floor(Date.now() / 30000)));
    await expect(empPage).toHaveURL(/\/attendance$/);
    await expect(empPage.locator('#snap')).toContainText('Clock In Now');
  } finally {
    await empContext.close();
  }
  expect(errors).toEqual([]);
});
