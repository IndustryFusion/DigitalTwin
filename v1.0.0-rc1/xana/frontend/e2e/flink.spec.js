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
import { presetControls, setControls } from './helpers'

test.beforeEach(async ({ page }) => {
  await presetControls(page, { authEnabled: false, streaming: {} })
})

test('the Flink area: Health with the cluster beside one Kafka indicator, the jobs in Deployment; degraded and backpressured through the controls', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('navigation').getByRole('link', { name: 'Flink' }).click()
  await expect(page).toHaveURL(/\/flink$/)
  await expect(page.getByRole('heading', { name: 'Flink', level: 1 })).toBeVisible()
  await expect(page.getByRole('tab', { name: 'Health' })).toHaveAttribute('aria-selected', 'true')

  const cluster = page.getByRole('region', { name: 'Cluster' })
  await expect(cluster.getByText('1.20.4')).toBeVisible()
  await expect(cluster.getByTestId('slots')).toHaveText('6 slots, 2 free')
  await expect(cluster.getByTestId('stream-health')).toHaveText('Stream processing: Healthy')
  const lag = page.getByRole('region', { name: 'Kafka' })
  // The cluster left of Kafka.
  const [c, k] = [await cluster.boundingBox(), await lag.boundingBox()]
  expect(c.x + c.width).toBeLessThanOrEqual(k.x)
  expect(Math.abs(c.y - k.y)).toBeLessThan(2)
  await expect(lag.getByTestId('kafka-health')).toContainText('Kafka: Healthy')
  await expect(lag.locator('[data-topic="iff.alerts"]')).toBeHidden()
  await lag.getByText('Topics and consumers').click()
  await expect(lag.locator('[data-topic="iff.alerts"]')).toContainText('alertakafkabridge')
  await expect(lag.locator('[data-topic="iff.alerts.bulk"]')).toContainText('Up to date')

  await page.getByRole('tab', { name: 'Deployment' }).click()
  await expect(page).toHaveURL(/\/flink#deployment$/)
  const jobs = page.getByRole('region', { name: 'Jobs' })
  // The verdict is the Health pane's alone: the Jobs section links to it.
  await expect(jobs.getByRole('table', { name: 'Jobs' })).toBeVisible()
  await expect(jobs.getByTestId('stream-health')).toHaveCount(0)
  await expect(jobs.getByTestId('health-link')).toHaveAttribute('href', '#health')
  await expect(jobs.getByRole('table', { name: 'Statement sets' })).toHaveCount(0)
  await setControls(page, { streaming: { validationStopped: true, backpressure: true } })
  await page.getByRole('button', { name: 'Read again' }).click()
  await jobs.getByRole('button', { name: 'Vertices of Core Services' }).click()
  const vertices = jobs.getByRole('table', { name: 'Vertices of Core Services' })
  await expect(vertices.getByRole('row').nth(1)).toContainText('High')

  // A reload keeps the pane.
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Flink', level: 1 })).toBeVisible()
  await expect(page.getByRole('tab', { name: 'Deployment' })).toHaveAttribute('aria-selected', 'true')
  await expect(jobs.getByRole('table', { name: 'Jobs' })).toBeVisible()
  // The link leads to the one verdict, degraded with its reason.
  await jobs.getByTestId('health-link').click()
  await expect(page).toHaveURL(/\/flink#health$/)
  await expect(cluster.getByTestId('stream-health')).toHaveText('Stream processing: Degraded')
  await expect(cluster.getByText('SHACL validation is not running.')).toBeVisible()
})

test('Flink down: the Health pane says unhealthy with the reason and the address tried; the Jobs section no verdict', async ({ page }) => {
  await page.goto('/flink#health')
  const cluster = page.getByRole('region', { name: 'Cluster' })
  await expect(cluster.getByTestId('stream-health')).toHaveText('Stream processing: Healthy')
  await setControls(page, { streaming: { flinkDown: true } })
  await page.getByRole('button', { name: 'Read again' }).click()
  await expect(cluster.getByTestId('stream-health')).toHaveText('Stream processing: Unhealthy')
  await expect(cluster.getByTestId('stream-health-reason')).toHaveText("Flink can't be reached (ConnectError).")
  await expect(cluster.getByTestId('probe')).toHaveText('http://flink-deployment-rest.iff.svc.cluster.local:8081')
  await page.getByRole('tab', { name: 'Deployment' }).click()
  const jobs = page.getByRole('region', { name: 'Jobs' })
  await expect(jobs.getByText(/Flink can't be reached/)).toBeVisible()
  await expect(jobs.getByTestId('stream-health')).toHaveCount(0)
})

const PANES = [
  ['health', 'Health', ['Cluster', 'Kafka']],
  ['deployment', 'Deployment', ['Jobs', 'KMS packages']],
  ['logs', 'Logs', ['Job exceptions and restarts', 'History of KMS actions']],
]

for (const [id, label, regions] of PANES) {
  test(`/flink#${id} opens the ${label} pane with only its sections`, async ({ page }) => {
    await page.goto(`/flink#${id}`)
    await expect(page.getByRole('tab', { name: label })).toHaveAttribute('aria-selected', 'true')
    for (const name of regions) await expect(page.getByRole('region', { name })).toBeVisible()
    for (const [, , others] of PANES.filter(([other]) => other !== id)) {
      for (const name of others) await expect(page.getByRole('region', { name })).toHaveCount(0)
    }
  })
}

test('the panes by keyboard, each with its address; Back and Forward follow them', async ({ page }) => {
  await page.goto('/flink')
  await page.getByRole('tab', { name: 'Health' }).focus()
  await page.keyboard.press('ArrowRight')
  await expect(page).toHaveURL(/\/flink#deployment$/)
  await expect(page.getByRole('tab', { name: 'Deployment' })).toBeFocused()
  await page.keyboard.press('End')
  await expect(page).toHaveURL(/\/flink#logs$/)
  await expect(page.getByRole('region', { name: 'History of KMS actions' })).toBeVisible()
  await page.keyboard.press('ArrowRight')
  await expect(page).toHaveURL(/\/flink#health$/)
  await page.keyboard.press('ArrowLeft')
  await expect(page).toHaveURL(/\/flink#logs$/)
  await page.keyboard.press('Home')
  await expect(page).toHaveURL(/\/flink#health$/)
  await expect(page.getByRole('tab', { name: 'Health' })).toBeFocused()
  await page.goBack()
  await expect(page).toHaveURL(/\/flink#logs$/)
  await expect(page.getByRole('tab', { name: 'Logs' })).toHaveAttribute('aria-selected', 'true')
  await page.goForward()
  await expect(page.getByRole('region', { name: 'Cluster' })).toBeVisible()
})

test('Logs: the validation job\'s restarts and its exception, with the stack trace on request', async ({ page }) => {
  await page.goto('/flink#logs')
  const card = page.getByRole('region', { name: 'Job exceptions and restarts' })
  await expect(card.getByLabel('Job')).toHaveValue('b2d4f6a8b2d4f6a8b2d4f6a8b2d4f6a8')
  await expect(card.getByTestId('job-restarts')).toHaveText('2')
  const latest = card.getByTestId('job-exception').first()
  await expect(latest).toContainText('java.lang.IllegalStateException')
  await expect(latest).toContainText('Constraint record without an entity id')
  await expect(latest).toContainText('Join -> Calc -> Sink: alerts (1/1)')
  await latest.getByText('Stack trace').click()
  await expect(latest.getByText(/ConstraintJoin\.processElement/)).toBeVisible()
  await card.getByLabel('Job').selectOption({ label: 'Core Services (running)' })
  await expect(card.getByTestId('no-exceptions')).toBeVisible()
  await expect(card.getByTestId('job-restarts')).toHaveText('0')
})

test('Kafka unreachable: its section says what was tried, the rest stays', async ({ page }) => {
  await page.goto('/flink')
  const lag = page.getByRole('region', { name: 'Kafka' })
  await expect(lag.getByTestId('kafka-health')).toContainText('Kafka: Healthy')
  await setControls(page, { streaming: { lag: true } })
  await page.getByRole('button', { name: 'Read again' }).click()
  await expect(lag.getByTestId('kafka-health')).toContainText('Kafka: Degraded')
  await expect(lag.getByTestId('behind').first()).toContainText('alertakafkabridge')
  await setControls(page, { streaming: { kafkaDown: true } })
  await page.getByRole('button', { name: 'Read again' }).click()
  await expect(lag.getByText(/Kafka can't be read/)).toBeVisible()
  await expect(lag.getByTestId('kafka-health')).toHaveText('Kafka: Unhealthy')
  await expect(lag.getByTestId('probe')).toHaveText('my-cluster-kafka-bootstrap.iff.svc.cluster.local:9092')
  await expect(page.getByRole('region', { name: 'Cluster' }).getByTestId('stream-health')).toHaveText('Stream processing: Healthy')
})
