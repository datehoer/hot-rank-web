<script setup lang="ts">
import AppDialog from './AppDialog.vue'
import { ChevronLeftIcon, ChevronRightIcon } from '@heroicons/vue/16/solid'
import { useI18n } from 'vue-i18n'

import type { YellowCalendarData } from '@/api/hotRank'

defineProps<{
  show: boolean
  selectedMonth: Date
  monthNames: string[]
  weekDays: string[]
  calendarDays: { fullDate: Date; date: number; isToday: boolean; isCurrentMonth: boolean }[]
  loading: boolean
  error: string | null
  calendarData: YellowCalendarData | null
  daysUntilWeekend: number
}>()

const emit = defineEmits(['close', 'previous-month', 'next-month', 'today', 'retry'])
const { t } = useI18n()
</script>

<template>
  <AppDialog
    v-if="show"
    :title="t('app.calendarAndAlmanac')"
    class="max-w-4xl"
    @close="emit('close')"
  >
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-6">
      <div class="min-w-0 border-gray-200 dark:border-gray-700 lg:border-r lg:pr-6">
        <h2 class="text-base font-bold mb-4">> {{ t('app.calendar') }}</h2>

        <div class="flex justify-between items-center mb-4">
          <button
            class="hover:bg-gray-100 dark:hover:bg-gray-700 p-1 rounded"
            :aria-label="t('app.previousMonth')"
            @click="emit('previous-month')"
          >
            <ChevronLeftIcon class="h-5 w-5" />
          </button>
          <h2 aria-live="polite" class="text-base font-semibold">
            {{ selectedMonth.getFullYear() }}{{ t('app.year') }}
            {{ monthNames[selectedMonth.getMonth()] }}
          </h2>
          <button
            class="hover:bg-gray-100 dark:hover:bg-gray-700 p-1 rounded"
            :aria-label="t('app.nextMonth')"
            @click="emit('next-month')"
          >
            <ChevronRightIcon class="h-5 w-5" />
          </button>
        </div>

        <div class="w-full">
          <div class="grid grid-cols-7 gap-1 mb-2">
            <div
              v-for="day in weekDays"
              :key="day"
              class="text-center text-xs font-semibold text-gray-600 dark:text-gray-400 py-2"
            >
              {{ day }}
            </div>
          </div>
          <div class="grid grid-cols-7 gap-1">
            <div
              v-for="day in calendarDays"
              :key="day.fullDate.getTime()"
              :aria-current="day.isToday ? 'date' : undefined"
              class="aspect-square flex items-center justify-center text-sm rounded"
              :class="{
                'text-gray-600 dark:text-gray-300 opacity-90': !day.isCurrentMonth,
                'bg-black dark:bg-white text-white dark:text-black font-bold': day.isToday,
              }"
            >
              {{ day.date }}
            </div>
          </div>
        </div>

        <div class="mt-4">
          <button
            class="px-4 py-2 text-sm border hover:bg-gray-100 dark:border-gray-600 dark:hover:bg-gray-700 w-full"
            @click="emit('today')"
          >
            {{ t('app.backToday') }}
          </button>
        </div>
      </div>

      <div class="pl-0 lg:pl-6">
        <h2 class="text-base font-bold mb-4">> {{ t('app.almanac') }}</h2>

        <div v-if="loading" role="status" class="text-center py-8">
          <div class="text-sm text-gray-600 dark:text-gray-400">
            {{ t('app.loadingAlmanac') }}
          </div>
        </div>
        <div v-else-if="error" role="alert" class="text-center py-8">
          <div class="text-red-600 text-sm mb-2">{{ error }}</div>
          <button
            class="border px-3 py-1 text-sm hover:bg-gray-100 dark:border-gray-600 dark:hover:bg-gray-700"
            @click="emit('retry')"
          >
            {{ t('app.retryLoad') }}
          </button>
        </div>
        <div v-else-if="calendarData" class="space-y-4">
          <div class="space-y-2">
            <div class="text-sm">
              <span class="font-medium"> {{ t('app.gregorianCalendar') }}: </span>
              {{ calendarData.gregorian_calendar }}
            </div>
            <div class="text-sm">
              <span class="font-medium"> {{ t('app.lunarCalendar') }}: </span>
              {{ calendarData.lunar_calendar }}
            </div>
            <div class="text-sm">
              <span class="font-medium"> {{ t('app.daysUntilWeekend') }}: </span>
              {{
                daysUntilWeekend === 0
                  ? t('app.todayIsWeekend')
                  : `${daysUntilWeekend} ${t('app.days')}`
              }}
            </div>
          </div>

          <div>
            <h3 class="text-sm font-bold text-green-700 dark:text-green-500 mb-2">
              {{ t('app.goodActions') }}：
            </h3>
            <div class="flex flex-wrap gap-1">
              <span
                v-for="action in calendarData.good_actions"
                :key="action"
                class="inline-block px-2 py-1 text-xs bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-300 rounded border dark:border-green-700"
              >
                {{ action }}
              </span>
            </div>
          </div>

          <div>
            <h3 class="text-sm font-bold text-red-700 dark:text-red-500 mb-2">
              {{ t('app.badActions') }}：
            </h3>
            <div class="flex flex-wrap gap-1">
              <span
                v-for="action in calendarData.bad_actions"
                :key="action"
                class="inline-block px-2 py-1 text-xs bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-300 rounded border dark:border-red-700"
              >
                {{ action }}
              </span>
            </div>
          </div>
        </div>
        <div v-else class="text-center py-8">
          <div class="text-sm text-gray-500 dark:text-gray-400">
            {{ t('app.noAlmanacData') }}
          </div>
        </div>
      </div>
    </div>

    <div class="mt-6 flex justify-end">
      <button
        class="px-4 py-2 text-sm bg-black text-white hover:bg-gray-800 dark:bg-gray-700 dark:hover:bg-gray-600"
        @click="emit('close')"
      >
        {{ t('app.close') }}
      </button>
    </div>
  </AppDialog>
</template>
