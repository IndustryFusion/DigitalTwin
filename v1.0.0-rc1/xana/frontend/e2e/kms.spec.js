//
// Copyright (c) 2026 IndustryFusion Foundation
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//   http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.
//
import { test, expect } from '@playwright/test'
import { openSignedIn, presetControls, setControls } from './helpers'

test.describe('as kms-admin', () => {
test.beforeEach(async ({ page }) => {
  await presetControls(page, { authEnabled: true, kms: {} })
})

test('KMS packages: upload, deploy to the validation (the decision at once, a dry run on request), then see it in the deployer runs', async ({ page }) => {
  await openSignedIn(page, '/flink#deployment')
  const kms = page.getByRole('region', { name: 'KMS packages' })
  await expect(kms.getByTestId('kms-target-validation')).toContainText('example 0.9.0')

  await kms.getByLabel('Upload a package (.kms.zip)').setInputFiles({
    name: 'example-1.1.0.kms.zip', mimeType: 'application/zip', buffer: Buffer.from('PK\u0003\u0004'),
  })
  await expect(kms.getByText(/example 1\.1\.0 uploaded/)).toBeVisible()

  await kms.getByRole('button', { name: 'Deploy example 1.1.0 to Validation (Flink)…' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByTestId('kms-holds')).toContainText('Replaces example 0.9.0')
  // Prepared at upload: the decision at once, Deploy without waiting; the dry run is an option.
  await expect(dialog.getByTestId('kms-instant-decision')).toHaveText('Replaces the running validation: its alerts are raised again.')
  await dialog.getByRole('button', { name: 'Dry run' }).click()
  await expect(dialog.getByTestId('kms-dry-run')).toContainText('Succeeded', { timeout: 15_000 })
  await dialog.getByRole('button', { name: 'Deploy' }).click()
  // Deployed early: the validation runs the new package while its data is sent again.
  await expect(dialog.getByTestId('kms-catching-up')).toContainText(/Deployed, catching up.*Step \d of 9/, { timeout: 15_000 })
  await expect(dialog.getByTestId('kms-result')).toContainText('Succeeded', { timeout: 15_000 })
  await expect(dialog.getByTestId('kms-caught-up')).toHaveText('Deployed and caught up')
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()

  await expect(kms.getByTestId('kms-target-validation')).toContainText('example 1.1.0')
  await expect(kms.getByTestId('kms-action').first()).toContainText('Deploy to Validation (Flink)')
  await expect(kms.getByTestId('kms-action').nth(1)).toContainText('Dry run: Deploy to Validation (Flink)')
})

test('an upload is checked and built once before it can be deployed; the check is in the deployer runs', async ({ page }) => {
  await openSignedIn(page, '/flink#deployment')
  const kms = page.getByRole('region', { name: 'KMS packages' })
  await kms.getByLabel('Upload a package (.kms.zip)').setInputFiles({
    name: 'example-1.3.0.kms.zip', mimeType: 'application/zip', buffer: Buffer.from('PK\u0003\u0004'),
  })
  const row = kms.getByTestId('kms-package').filter({ hasText: 'example 1.3.0' })
  await expect(row.getByTestId('kms-status')).toHaveText('Preparing…')
  await expect(row.getByTestId('kms-status')).toHaveText('Ready to deploy', { timeout: 15_000 })
  await expect(row.getByRole('button', { name: 'Deploy example 1.3.0 to Validation (Flink)…' })).toBeEnabled()
  await expect(kms.getByTestId('kms-action').filter({ hasText: 'Verify' }).first()).toContainText('example 1.3.0')
})

test('a package the verification rejects: its problems, no deploy, but it can be removed', async ({ page }) => {
  await openSignedIn(page, '/flink#deployment')
  await setControls(page, { kms: { rejectVerify: true } })
  const kms = page.getByRole('region', { name: 'KMS packages' })
  await kms.getByLabel('Upload a package (.kms.zip)').setInputFiles({
    name: 'example-1.4.0.kms.zip', mimeType: 'application/zip', buffer: Buffer.from('PK\u0003\u0004'),
  })
  const row = kms.getByTestId('kms-package').filter({ hasText: 'example 1.4.0' })
  await expect(row.getByTestId('kms-status')).toHaveText('Rejected', { timeout: 15_000 })
  await expect(row.getByTestId('kms-problems')).toContainText('ex:Pump has no sh:NodeShape')
  await expect(row.getByRole('button', { name: 'Deploy example 1.4.0 to Validation (Flink)…' })).toBeDisabled()
  await expect(row.getByRole('button', { name: 'Remove example 1.4.0…' })).toBeEnabled()
})

test('remove a package from the list: the running one cannot be removed, another one can', async ({ page }) => {
  await openSignedIn(page, '/flink#deployment')
  const kms = page.getByRole('region', { name: 'KMS packages' })
  // The running one: deploy example 1.0.0, then its Remove… is disabled, saying why.
  await kms.getByRole('button', { name: 'Deploy example 1.0.0 to Validation (Flink)…' }).click()
  const deploy = page.getByRole('dialog')
  await deploy.getByRole('button', { name: 'Deploy' }).click()
  await expect(deploy.getByTestId('kms-result')).toContainText('Succeeded', { timeout: 15_000 })
  await deploy.getByRole('button', { name: 'Close', exact: true }).click()
  await expect(kms.getByTestId('kms-target-validation')).toContainText('example 1.0.0')
  const running = kms.getByRole('button', { name: 'Remove example 1.0.0…' })
  await expect(running).toBeDisabled()
  await expect(running).toHaveAttribute('title', 'The validation runs this package: undeploy it or deploy another one first.')
  await kms.getByLabel('Upload a package (.kms.zip)').setInputFiles({
    name: 'example-1.2.0.kms.zip', mimeType: 'application/zip', buffer: Buffer.from('PK\u0003\u0004'),
  })
  await expect(kms.getByText(/example 1\.2\.0 uploaded/)).toBeVisible()
  await kms.getByRole('button', { name: 'Remove example 1.2.0…' }).click()
  const dialog = page.getByRole('dialog', { name: 'Remove example 1.2.0?' })
  await expect(dialog).toContainText('XANA forgets the uploaded file.')
  await dialog.getByRole('button', { name: 'Remove' }).click()
  await expect(dialog).toBeHidden()
  await expect(kms.getByTestId('kms-package').filter({ hasText: 'example 1.2.0' })).toHaveCount(0)
  await expect(kms.getByTestId('kms-action').first()).toContainText('Removed from the list')
  await expect(kms.getByTestId('kms-action').first()).toContainText('example 1.2.0')
})

test('undeploy the validation from its job, with a dry run and a confirmation', async ({ page }) => {
  await openSignedIn(page, '/flink#deployment')
  const jobs = page.getByRole('region', { name: 'Jobs' })
  await jobs.getByRole('button', { name: 'Undeploy iff/shacl-validation…' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByTestId('kms-holds')).toContainText('Stops the validation job and removes example 0.9.0')
  await expect(dialog.getByTestId('kms-dry-run')).toContainText('Succeeded', { timeout: 15_000 })
  await dialog.getByRole('button', { name: 'Undeploy' }).click()
  await expect(dialog.getByTestId('kms-result')).toContainText('Succeeded', { timeout: 15_000 })
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  await expect(page.getByRole('region', { name: 'KMS packages' }).getByTestId('kms-target-validation')).toContainText('No package deployed')
})

test('Logs: a deploy is in the history of KMS actions with its operator, package, version and result', async ({ page }) => {
  await openSignedIn(page, '/flink#deployment')
  const kms = page.getByRole('region', { name: 'KMS packages' })
  await kms.getByRole('button', { name: 'Deploy example 1.0.0 to Validation (Flink)…' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Deploy' }).click()
  await expect(dialog.getByTestId('kms-result')).toContainText('Succeeded', { timeout: 15_000 })
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  await page.getByRole('tab', { name: 'Logs' }).click()
  await expect(page).toHaveURL(/\/flink#logs$/)
  const history = page.getByRole('region', { name: 'History of KMS actions' })
  const latest = history.getByTestId('kms-history-entry').first()
  await expect(latest.getByRole('cell').nth(1)).toHaveText('operator')
  await expect(latest.getByRole('cell').nth(2)).toHaveText('Deploy to Validation (Flink)')
  await expect(latest.getByRole('cell').nth(3)).toHaveText('example')
  await expect(latest.getByRole('cell').nth(4)).toHaveText('1.0.0')
  await expect(latest.getByRole('cell').nth(5)).toHaveText('Succeeded')
  // The undeploy an operator without kms-admin asked for, refused, with the reason.
  const refused = history.getByTestId('kms-history-entry').filter({ hasText: 'kim' })
  await expect(refused).toContainText('Refused')
  await expect(refused).toContainText('Only an operator with the role kms-admin can deploy packages.')
})

test('the Data Explorer imports a .kms.zip: the main model, dry run first', async ({ page }) => {
  await openSignedIn(page, '/explorer?type=Machine')
  await page.getByRole('button', { name: 'Import…' }).click()
  const dialog = page.getByRole('dialog', { name: 'Import entities' })
  await dialog.getByLabel('File with NGSI-LD entities (JSON)').setInputFiles({
    name: 'example-1.2.0.kms.zip', mimeType: 'application/zip', buffer: Buffer.from('PK\u0003\u0004'),
  })
  const region = dialog.getByRole('region', { name: 'KMS package' })
  await expect(region.getByTestId('kms-dry-run')).toContainText('Succeeded', { timeout: 15_000 })
  await expect(region.getByTestId('kms-count-create')).toHaveText('14')
  await region.getByRole('button', { name: 'Import' }).click()
  await expect(dialog.getByTestId('kms-result')).toContainText('Succeeded', { timeout: 15_000 })
  await dialog.getByRole('button', { name: 'Done' }).click()
})

})

test.describe('without kms-admin', () => {
test.beforeEach(async ({ page }) => {
  await presetControls(page, { authEnabled: true, kms: { notAdmin: true } })
})

test('KMS packages without kms-admin: upload, but no deploy or undeploy', async ({ page }) => {
  await openSignedIn(page, '/flink#deployment')
  const kms = page.getByRole('region', { name: 'KMS packages' })
  await expect(kms.getByTestId('kms-no-deploy')).toHaveText('Only an operator with the role kms-admin can deploy to the validation.')
  await expect(kms.getByRole('button', { name: /Deploy|Undeploy/ })).toHaveCount(0)
  await expect(page.getByRole('region', { name: 'Jobs' }).getByRole('button', { name: /Undeploy/ })).toHaveCount(0)
})
})
