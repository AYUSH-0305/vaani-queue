/**
 * Drives the whole running stack through the console, breaks it, and checks that it recovers.
 * Also takes the screenshots used in the README. Start from an empty database.
 */
import AxeBuilder from '@axe-core/playwright'
import { expect, type Page, test } from '@playwright/test'

const SHOTS = '../docs/screenshots'
const DESKTOP = { width: 1280, height: 860 }
const MOBILE = { width: 390, height: 844 }

function wav(seconds: number, pitch: number): Buffer {
  const rate = 8000
  const samples = Math.floor(seconds * rate)
  const file = Buffer.alloc(44 + samples)
  file.write('RIFF', 0)
  file.writeUInt32LE(36 + samples, 4)
  file.write('WAVEfmt ', 8)
  file.writeUInt32LE(16, 16)
  file.writeUInt16LE(1, 20)
  file.writeUInt16LE(1, 22)
  file.writeUInt32LE(rate, 24)
  file.writeUInt32LE(rate, 28)
  file.writeUInt16LE(1, 32)
  file.writeUInt16LE(8, 34)
  file.write('data', 36)
  file.writeUInt32LE(samples, 40)
  for (let i = 0; i < samples; i++) {
    file[44 + i] = 128 + Math.round(40 * Math.sin((2 * Math.PI * pitch * i) / rate))
  }
  return file
}

async function shoot(page: Page, name: string) {
  await page.evaluate(() => document.fonts.ready)
  for (const [size, viewport] of Object.entries({ desktop: DESKTOP, mobile: MOBILE })) {
    await page.setViewportSize(viewport)
    // The page itself must never scroll sideways, whatever the content.
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    )
    expect(overflow, `${name} on ${size}`).toBeLessThanOrEqual(0)
    const report = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
      .analyze()
    expect(report.violations, `${name} on ${size}`).toEqual([])
    await page.screenshot({ path: `${SHOTS}/${name}-${size}.png`, fullPage: true })
  }
  await page.setViewportSize(DESKTOP)
}

async function upload(page: Page, name: string, audio: Buffer, language: string) {
  await page.goto('/console/')
  await page.getByLabel('Spoken language').selectOption(language)
  await page
    .getByLabel('Choose audio files')
    .setInputFiles({ name, mimeType: 'audio/wav', buffer: audio })
  await page.getByRole('link', { name: 'Added, open it' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(name)
}

const done = (page: Page) => page.locator('.story').getByText('Done', { exact: true })

/** Leaving the page too early would cancel the save. */
async function saved(page: Page, change: () => Promise<void>) {
  const reply = page.waitForResponse(
    (r) => r.url().endsWith('/mock/faults') && r.request().method() === 'PUT',
  )
  await change()
  expect((await reply).ok()).toBe(true)
}

test.describe.configure({ mode: 'serial' })

test('empty console', async ({ page }) => {
  await page.goto('/console/')
  await expect(page.getByText('No jobs yet')).toBeVisible()
  await shoot(page, 'jobs-empty')
})

test('a failure is shown and repeats are recognised', async ({ page }) => {
  await page.goto('/console/')
  const picker = page.getByLabel('Choose audio files')
  await picker.setInputFiles({
    name: 'notes.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('x'),
  })
  await expect(page.getByText('could not be read as audio')).toBeVisible()
  await upload(page, 'platform-announcement-hindi.wav', wav(9, 300), 'hi-IN')
  await expect(done(page)).toBeVisible({ timeout: 30_000 })
  await page.goto('/console/')
  await page.getByLabel('Spoken language').selectOption('hi-IN')
  await picker.setInputFiles({ name: 'copy.wav', mimeType: 'audio/wav', buffer: wav(9, 300) })
  await expect(page.getByRole('link', { name: 'Already added, open it' })).toBeVisible()
})

test('each script renders in its own font', async ({ page }) => {
  for (const [name, language, font, script] of [
    ['clinic-reminder-tamil.wav', 'ta-IN', 'Anek Tamil Variable', /\p{Script=Tamil}+/u],
    ['market-prices-telugu.wav', 'te-IN', 'Anek Telugu Variable', /\p{Script=Telugu}+/u],
    ['road-closure-bengali.wav', 'bn-IN', 'Anek Bangla Variable', /\p{Script=Bengali}+/u],
  ] as const) {
    await upload(page, name, wav(12, 200 + name.length * 9), language)
    const transcript = page.locator('.transcript')
    await expect(transcript).toHaveAttribute('lang', language, { timeout: 30_000 })
    // Spaces and punctuation come from the Latin font, so ask only about the script itself.
    const text = script.exec(await transcript.innerText())?.[0]
    if (!text) throw new Error(`No ${language} letters in the transcript`)
    // Browsers fetch a font only once text needs it, so this may take a moment.
    await expect
      .poll(() => page.evaluate(([f, t]) => document.fonts.check(`20px "${f}"`, t), [font, text]))
      .toBe(true)
    await shoot(page, `transcript-${language}`)
  }
})

test('retries, a dead worker, and recovery on one graph', async ({ page }) => {
  await page.goto('/console/faults')
  await saved(page, () =>
    page.getByRole('group', { name: 'Overloaded (503)' }).getByLabel('Always').click(),
  )
  await expect(
    page.getByRole('group', { name: 'Overloaded (503)' }).getByLabel('Always'),
  ).toBeChecked()
  await upload(page, 'district-court-hearing-hindi.wav', wav(75, 410), 'hi-IN')
  const url = page.url()
  await expect(page.getByText(/^Attempt 3 failed/)).toBeVisible({ timeout: 60_000 })

  await page.goto('/console/faults')
  await page.getByLabel('Kill the next worker').selectOption('batch_starting:after')
  await page.getByRole('button', { name: 'Set the trap' }).click()
  await expect(page.getByText('Waiting to kill a worker')).toBeVisible()
  await shoot(page, 'faults')
  await saved(page, () => page.getByRole('button', { name: 'Clear all faults' }).click())

  await page.goto(url)
  await expect(done(page)).toBeVisible({ timeout: 120_000 })
  await expect(page.locator('.story')).toContainText('1 worker died and another took over')
  await expect(page.getByText('It had already started')).toBeVisible()
  await shoot(page, 'job-recovered')
})

test('an empty wallet pauses the queue until someone resumes it', async ({ page }) => {
  await page.goto('/console/faults')
  await saved(page, () => page.getByLabel(/Account has no credits/).click())
  await expect(page.getByLabel(/Account has no credits/)).toBeChecked()
  await upload(
    page,
    'customer-support-call-recording-2026-12-22-bengaluru-koramangala-branch-second-floor-desk-14-final-v2.wav',
    wav(6, 500),
    'en-IN',
  )
  const url = page.url()
  await expect(page.getByRole('region', { name: 'Queue paused' })).toBeVisible({ timeout: 30_000 })
  await shoot(page, 'job-paused')
  await page.goto('/console/system')
  await expect(page.getByText('Still paused.')).toBeVisible()
  await shoot(page, 'system-paused')
  await page.goto('/console/faults')
  await saved(page, () => page.getByLabel(/Account has no credits/).click())
  await expect(page.getByLabel(/Account has no credits/)).not.toBeChecked()
  await page.getByRole('button', { name: 'Resume queue' }).click()
  await page.goto(url)
  await expect(done(page)).toBeVisible({ timeout: 30_000 })
})

test('job list on both sizes', async ({ page }) => {
  await page.goto('/console/')
  await expect(page.getByRole('row')).toHaveCount(7)
  await shoot(page, 'jobs')
  await page.getByRole('button', { name: /^Needs attention/ }).click()
  await expect(page.getByText('No jobs match these filters.')).toBeVisible()
})

test('the service going away is reported', async ({ page }) => {
  await page.goto('/console/')
  await expect(page.getByRole('row')).toHaveCount(7)
  await page.route('**/jobs?*', (route) => route.abort())
  await expect(page.getByText('Showing the last data received')).toBeVisible({ timeout: 15_000 })
  await shoot(page, 'jobs-offline')
})
