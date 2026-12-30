<template>
  <v-dialog
    max-width="720"
    :model-value="changelogDialogOpen"
    persistent
    scrollable
    @update:model-value="handleVisibilityChange"
  >
    <v-card>
      <v-card-title class="d-flex align-center">
        <v-icon class="mr-2">mdi-history</v-icon>
        {{ changelogDialogMode === 'update' ? '更新内容' : '更新日志' }}
        <v-spacer />
        <v-btn aria-label="关闭" icon="mdi-close" variant="text" @click="closeChangelogDialog" />
      </v-card-title>
      <v-divider />
      <v-card-text v-if="changelogError">
        <v-alert type="error" variant="tonal">
          {{ changelogError }}
          <template #append>
            <v-btn variant="text" @click="retryLoad">重试</v-btn>
          </template>
        </v-alert>
      </v-card-text>
      <v-card-text v-else-if="changelogDialogEntries.length === 0">
        <v-alert type="info" variant="tonal">暂无更新日志</v-alert>
      </v-card-text>
      <v-card-text v-else>
        <section
          v-for="entry in changelogDialogEntries"
          :key="entry.version ?? 'unreleased'"
          class="mb-6"
        >
          <div class="d-flex align-baseline ga-3 mb-2">
            <h2 class="text-h6">{{ entry.version ? `v${entry.version}` : '未发布' }}</h2>
            <span v-if="entry.date" class="text-caption text-medium-emphasis">
              {{ entry.date }}
            </span>
          </div>
          <div v-for="section in entry.sections" :key="section.title" class="mb-3">
            <h3 class="text-subtitle-1 mb-1">{{ section.title }}</h3>
            <ul class="ps-5">
              <li v-for="(item, index) in section.items" :key="index" class="mb-1">
                {{ item }}
              </li>
            </ul>
          </div>
        </section>
      </v-card-text>
      <v-card-actions>
        <v-spacer />
        <v-btn color="primary" @click="closeChangelogDialog">
          {{ changelogDialogMode === 'update' ? '知道了' : '关闭' }}
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script lang="ts" setup>
import { useChangelog } from '@/composables/useChangelog'

const {
  changelogDialogOpen,
  changelogDialogMode,
  changelogDialogEntries,
  changelogError,
  closeChangelogDialog,
  openChangelogHistory,
} = useChangelog()

function handleVisibilityChange(open: boolean): void {
  if (!open) closeChangelogDialog()
}

function retryLoad(): void {
  void openChangelogHistory()
}
</script>
