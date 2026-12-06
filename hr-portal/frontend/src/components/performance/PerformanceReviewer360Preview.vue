<template>
  <div class="r360-preview" aria-label="360°评估详情">
    <div class="r360-card-wrap" :class="{ 'r360-card-wrap--preview': !hasRuntimeReviewers }">
      <PerformancePromptNotice v-if="deadlinePassed" class="r360-deadline" type="warning" multiline role="status">
        <template #icon><PerformanceWarningFilledIcon inline /></template>
        该环节已于 {{ formatDisplayDateTime(deadlineAt) }}（GMT+8） 截止；如有疑问，请联系你的 HRBP。
      </PerformancePromptNotice>
      <!-- 信息条：已评估 1/1：直属上级 1 -->
      <div v-if="namedFeedback && (!hasRuntimeReviewers || evaluateRatio || expectedCount !== 0)" class="r360-info" :class="{ 'r360-info--empty-roster': emptyRoster }">
        <span class="r360-info__label">已评估</span>
        <PerformanceEvaluateRatioPopover v-if="hasRuntimeReviewers" :completion="evaluatedProgress" :ratio="evaluateRatio" :can-remind="canRemind" @remind="emit('remind')" />
        <span v-else ref="evaluatedAnchor" class="r360-info__num" tabindex="0" @mouseenter="evaluatedTooltipOpen = true" @mouseleave="evaluatedTooltipOpen = false" @focusin="evaluatedTooltipOpen = true" @focusout="evaluatedTooltipOpen = false">{{ evaluatedProgress }}</span>
        <span v-if="!hasRuntimeReviewers" class="r360-info__colon">：</span>
        <span v-if="!hasRuntimeReviewers" class="r360-info__relation">{{ relationLabel }}</span>
        <span v-if="!hasRuntimeReviewers" ref="relationAnchor" class="r360-info__num" tabindex="0" @mouseenter="relationTooltipOpen = true" @mouseleave="relationTooltipOpen = false" @focusin="relationTooltipOpen = true" @focusout="relationTooltipOpen = false">{{ relationTotal }}</span>
        <template v-if="relationGroups.length">
          <span class="r360-info__colon">：</span>
          <span v-for="group in relationGroups" :key="group.label" class="r360-info__relation">
            {{ group.label }}
            <button type="button" class="r360-info__num r360-info__relation-trigger" :aria-label="`${group.label} ${group.rows.length} 人`" @mouseenter="openRelation($event, group.rows)" @mouseleave="relationTooltipOpen = false" @focus="openRelation($event, group.rows)" @blur="relationTooltipOpen = false">{{ group.rows.length }}</button>
          </span>
        </template>
        <template v-if="rosterTaskId">
          <PerformanceProfileSeparator class="r360-info__separator" />
          <PerformanceManageReviewersButton @click="manageOpen = true" />
        </template>
      </div>
      <PerformanceManageReviewersDialog v-if="rosterTaskId && manageOpen" :key="rosterTaskId" :task-id="rosterTaskId" @close="manageOpen = false" />
      <PerformancePopover :visible="evaluatedTooltipOpen" :anchor="evaluatedAnchor" width="auto" :gap="8" name="r360-evaluated-tooltip" class="is-dark" @close="evaluatedTooltipOpen = false">
        <div class="r360-tooltip__stat">已评估: {{ effectiveEvaluatedCount }}</div>
        <div class="r360-tooltip__people"><span v-for="(row, index) in visibleEvaluatedReviewers" :key="`evaluated-${index}`" class="r360-tooltip__person"><UiPersonAvatar class="r360-avatar" :avatar-url="row?.avatarUrl" :fallback-text="row?.fallbackText" /><span>{{ row.name }}</span></span></div>
      </PerformancePopover>
      <PerformancePopover :visible="namedFeedback && relationTooltipOpen" :anchor="relationAnchor" width="auto" :gap="8" name="r360-relation-tooltip" class="is-dark" @close="relationTooltipOpen = false">
        <div class="r360-tooltip__people" aria-label="关系人员"><span v-for="(row, index) in hasRuntimeReviewers ? relationRows : visibleReviewers" :key="`relation-${index}`" class="r360-tooltip__person"><UiPersonAvatar class="r360-avatar" :avatar-url="row.avatarUrl" :fallback-text="row.fallbackText" /><span>{{ row.name }}</span></span></div>
      </PerformancePopover>

      <PerformancePromptNotice v-if="visibility === 'hidden' || detailMode === 'voluntary_only'" type="warning" multiline>{{ visibility === 'hidden' ? '已提交评价人数未达到匿名下限，暂不可查看评价详情。' : '已提交评价人数未达到匿名下限，当前仅展示自愿评价内容。' }}</PerformancePromptNotice>

      <!-- 表头：默认灰底黑字，打开后浅蓝底蓝字；同一时刻只打开一个 -->
      <div v-if="!emptyRoster" ref="filterRoot" class="r360-head">
        <div v-for="filter in filters" :key="filter.key" class="r360-head__filter-wrap" @keydown="navigatePopup($event, () => dismissFilter(filter.key))" @focusout="closeOnFocusout($event, () => dismissFilter(filter.key))">
          <UiButton variant="text" class="r360-head__filter" :class="{ 'is-open': openFilter === filter.key, 'is-selected': selectedFilters[filter.key] }" :aria-expanded="openFilter === filter.key" aria-haspopup="listbox" @click="toggleFilter(filter.key, $event)" @keydown.down.prevent.stop="toggleFilter(filter.key, $event)">
            <span class="r360-head__filter-text">{{ filter.label }}</span>
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m3.414 7.086-.707.707a1 1 0 0 0 0 1.414l7.778 7.778a2 2 0 0 0 2.829 0l7.778-7.778a1 1 0 0 0 0-1.414l-.707-.707a1 1 0 0 0-1.415 0l-7.07 7.07-7.072-7.07a1 1 0 0 0-1.414 0Z" fill="currentColor"/></svg>
          </UiButton>
          <div v-if="openFilter === filter.key" class="r360-head__menu" role="listbox" :aria-label="filter.label">
            <UiButton v-for="option in filterOptions(filter.key)" :key="option.value" variant="text" class="r360-head__option" role="option" tabindex="-1" :aria-selected="selectedFilters[filter.key] === option.value" @click="selectFilter(filter.key, option.value, $event)">
              <span>{{ option.label }}</span>
              <PerformanceSymbol v-if="selectedFilters[filter.key] === option.value" name="ListCheckBoldOutlined" selection />
            </UiButton>
          </div>
        </div>
      </div>

      <!-- 工具行：详情视图下拉 + 排序 + 收起详情（REA ud__button--text） -->
      <div v-if="!emptyRoster" class="r360-tools">
        <div ref="viewRoot" class="r360-view-dropdown" @keydown="navigatePopup($event, () => viewMenuOpen = false)" @focusout="closeOnFocusout($event, () => viewMenuOpen = false)">
          <UiButton variant="text" class="r360-tools__btn r360-tools__btn--view" :aria-expanded="viewMenuOpen" aria-haspopup="menu" @click="toggleViewMenu($event)" @keydown.down.prevent.stop="toggleViewMenu($event)">
            <span class="r360-icon">
              <svg v-if="viewMode === 'card'" width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M2 4a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V4Zm2 0v16h16V4H4Z" fill="currentColor"/><path d="M12.5 7a1 1 0 1 0 0 2H17a1 1 0 1 0 0-2h-4.5ZM6 8a1 1 0 0 1 1-1h2a1 1 0 1 1 0 2H7a1 1 0 0 1-1-1Zm6.5 3a1 1 0 1 0 0 2H17a1 1 0 1 0 0-2h-4.5ZM6 12a1 1 0 0 1 1-1h2a1 1 0 1 1 0 2H7a1 1 0 0 1-1-1Zm6.5 3a1 1 0 1 0 0 2H17a1 1 0 1 0 0-2h-4.5ZM6 16a1 1 0 0 1 1-1h2a1 1 0 1 1 0 2H7a1 1 0 0 1-1-1Z" fill="currentColor"/></svg>
              <svg v-else width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M2 4a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V4Zm7.5 0v4H20V4H9.5Zm0 6v4H20v-4H9.5Zm-2 4v-4H4v4h3.5ZM4 16v4h3.5v-4H4Zm5.5 0v4H20v-4H9.5Zm-2-12H4v4h3.5V4Z" fill="currentColor"/></svg>
            </span>
            <span class="r360-tools__view-text">{{ viewMode === 'card' ? '详情视图' : '表格视图' }}</span>
            <span class="r360-icon r360-icon--end"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m3.414 7.086-.707.707a1 1 0 0 0 0 1.414l7.778 7.778a2 2 0 0 0 2.829 0l7.778-7.778a1 1 0 0 0 0-1.414l-.707-.707a1 1 0 0 0-1.415 0l-7.07 7.07-7.072-7.07a1 1 0 0 0-1.414 0Z" fill="currentColor"/></svg></span>
          </UiButton>
          <div v-if="viewMenuOpen" class="r360-view-menu" role="menu" aria-label="选择视图">
            <button type="button" class="r360-view-menu__item" :class="{ 'is-active': viewMode === 'card' }" role="menuitemradio" tabindex="-1" :aria-checked="viewMode === 'card'" @click="switchView('card')">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M2 4a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V4Zm2 0v16h16V4H4Z" fill="currentColor"/><path d="M12.5 7a1 1 0 1 0 0 2H17a1 1 0 1 0 0-2h-4.5ZM6 8a1 1 0 0 1 1-1h2a1 1 0 1 1 0 2H7a1 1 0 0 1-1-1Zm6.5 3a1 1 0 1 0 0 2H17a1 1 0 1 0 0-2h-4.5ZM6 12a1 1 0 0 1 1-1h2a1 1 0 1 1 0 2H7a1 1 0 1 1 0-2Zm6.5 3a1 1 0 1 0 0 2H17a1 1 0 1 0 0-2h-4.5ZM6 16a1 1 0 0 1 1-1h2a1 1 0 1 1 0 2H7a1 1 0 1 1 0-2Z" fill="currentColor"/></svg>
              <span>详情视图</span><PerformanceSymbol v-if="viewMode === 'card'" name="ListCheckBoldOutlined" selection class="r360-view-menu__check" />
            </button>
            <button type="button" class="r360-view-menu__item" :class="{ 'is-active': viewMode === 'table' }" role="menuitemradio" tabindex="-1" :aria-checked="viewMode === 'table'" @click="switchView('table')">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M2 4a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V4Zm7.5 0v4H20V4H9.5Zm0 6v4H20v-4H9.5Zm-2 4v-4H4v4h3.5ZM4 16v4h3.5v-4H4Zm5.5 0v4H20v-4H9.5Zm-2-12H4v4h3.5V4Z" fill="currentColor"/></svg>
              <span>表格视图</span><PerformanceSymbol v-if="viewMode === 'table'" name="ListCheckBoldOutlined" selection class="r360-view-menu__check" />
            </button>
          </div>
        </div>
        <span class="r360-tools__spacer"></span>
        <UiButton variant="text" class="r360-tools__btn r360-tools__btn--sort" :disabled="!namedFeedback" :aria-label="nameOrder === 'desc' ? '按姓名升序' : '按姓名降序'" @click="nameOrder = nameOrder === 'desc' ? 'asc' : 'desc'">
          <span class="r360-icon"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M17 1.333h-1.803s-.419.137-.498.343l-3.664 9.598a.533.533 0 0 0 .498.724h.978a.533.533 0 0 0 .5-.347l.664-1.785h4.841l.663 1.786c.078.21.277.348.5.348h.987a.533.533 0 0 0 .498-.724l-3.666-9.6A.533.533 0 0 0 17 1.333Zm.725 6.4h-3.264l1.605-4.316h.05l1.61 4.316Zm-6.175 6.4c0-.294.238-.533.533-.533h8.522c.295 0 .534.239.534.534v.703c0 .154-.067.3-.183.402l-6.068 5.298h5.717c.295 0 .534.24.534.534v1.063a.533.533 0 0 1-.534.533h-8.522a.533.533 0 0 1-.534-.534v-.973c0-.154.067-.3.183-.402l5.763-5.027h-5.412a.533.533 0 0 1-.534-.534v-1.063Zm-8.923 2.534h2.705V3.2c0-.294.238-.533.533-.533h.933c.295 0 .534.239.534.533v19.16a.533.533 0 0 1-.965.314l-4-5.499a.32.32 0 0 1 .26-.508Z" fill="currentColor"/></svg></span>
          排序
        </UiButton>
        <UiButton variant="text" class="r360-tools__btn r360-tools__btn--collapse" :aria-expanded="allExpanded" :aria-label="allExpanded ? '收起详情' : '展开详情'" :disabled="hasRuntimeReviewers && !runtimeReviewers.length" @click="toggleExpanded">
          <svg v-if="allExpanded" class="r360-collapse-icon" width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path fill-rule="evenodd" clip-rule="evenodd" d="M17.468 5a.25.25 0 0 1 .25.25v2.419h1.572a.2.2 0 0 1 .08.017l.036.02a.2.2 0 0 1 .076.222l-.028.057-2.307 3.265a.2.2 0 0 1-.282.045l-.044-.045-2.307-3.265a.2.2 0 0 1 .11-.308l.053-.007 1.572-.001V5.25a.25.25 0 0 1 .25-.25h.969Zm0 13.5a.25.25 0 0 0 .25-.25v-2.419h1.572a.2.2 0 0 0 .08-.017l.036-.02a.2.2 0 0 0 .076-.222l-.028-.057-2.307-3.265a.2.2 0 0 0-.282-.045l-.044.045-2.307 3.265a.2.2 0 0 0 .11.308l.053.007 1.572.001v2.419c0 .138.112.25.25.25h.969Zm-4.53-2.073c.18 0 .332.128.367.299l.007.076v.679a.375.375 0 0 1-.3.367l-.075.008H4.875a.375.375 0 0 1-.367-.3l-.008-.075v-.68c0-.18.129-.332.3-.367l.075-.007h8.062Zm0-5.479c.18 0 .332.129.367.3l.007.075v.68a.375.375 0 0 1-.3.367l-.075.007H4.875a.375.375 0 0 1-.367-.299l-.008-.076v-.679c0-.181.129-.332.3-.367l.075-.008h8.062Zm0-5.478c.18 0 .332.128.367.3l.007.075v.68a.375.375 0 0 1-.3.366l-.075.008H4.875a.375.375 0 0 1-.367-.3L4.5 6.525v-.68c0-.18.129-.331.3-.366l.075-.008h8.062z" fill="currentColor"/></svg>
          <svg v-else class="r360-collapse-icon" width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path fill-rule="evenodd" clip-rule="evenodd" d="M17.468 11a.25.25 0 0 0 .25-.25V8.665h1.572a.2.2 0 0 0 .08-.017l.036-.02a.2.2 0 0 0 .076-.221l-.028-.058-2.307-3.264a.201.201 0 0 0-.282-.046l-.044.046-2.307 3.264a.2.2 0 0 0 .11.308l.053.008h1.572v2.085c0 .138.112.25.25.25h.969Zm0 1.5a.25.25 0 0 1 .25.25v2.085h1.572a.2.2 0 0 1 .08.017l.036.02a.2.2 0 0 1 .076.222l-.028.057-2.307 3.265a.2.2 0 0 1-.282.046l-.044-.046-2.307-3.265a.2.2 0 0 1 .11-.308l.053-.007h1.572V12.75a.25.25 0 0 1 .25-.25h.969Zm-4.53 3.927c.18 0 .332.128.367.299l.007.076v.679a.375.375 0 0 1-.3.367l-.075.008H4.875a.375.375 0 0 1-.367-.3l-.008-.075v-.68c0-.18.129-.332.3-.367l.075-.007h8.062Zm0-5.479c.18 0 .332.129.367.3l.007.075v.68a.375.375 0 0 1-.3.367l-.075.007H4.875a.375.375 0 0 1-.367-.299l-.008-.076v-.679c0-.181.129-.332.3-.367l.075-.008h8.062Zm0-5.478c.18 0 .332.128.367.3l.007.075v.68a.375.375 0 0 1-.3.366l-.075.008H4.875a.375.375 0 0 1-.367-.3L4.5 6.525v-.68c0-.18.129-.331.3-.366l.075-.008h8.062Z" fill="currentColor"/></svg>
          {{ allExpanded ? '收起详情' : '展开详情' }}
        </UiButton>
      </div>

      <!-- 卡片视图：模板预览保留单卡；运行态按评估人独立展开并渲染真实答案 -->
      <div v-if="viewMode === 'card' && hasRuntimeReviewers" class="r360-runtime-cards">
        <article v-for="reviewer in runtimeReviewers" :key="reviewerKey(reviewer)" class="r360-runtime-card">
          <button type="button" class="r360-card__toggle r360-runtime-card__toggle" :aria-expanded="isReviewerExpanded(reviewerKey(reviewer))" :aria-label="isReviewerExpanded(reviewerKey(reviewer)) ? '收起详情' : '展开详情'" @click="toggleReviewer(reviewerKey(reviewer))">
            <svg v-if="isReviewerExpanded(reviewerKey(reviewer))" width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M11.22 18.46a1 1 0 0 0 1.56 0l8.305-10.334a1 1 0 0 0-.78-1.626H3.696a1 1 0 0 0-.78 1.626L11.22 18.46Z" fill="currentColor"/></svg>
            <svg v-else width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M18.627 11.22a1 1 0 0 1 0 1.56L8.291 21.084a1 1 0 0 1-1.626-.78V3.696a1 1 0 0 1 1.626-.78l10.335 8.305Z" fill="currentColor"/></svg>
          </button>
          <div class="r360-runtime-card__main" @click="toggleReviewer(reviewerKey(reviewer))">
            <div class="r360-card__first">
              <PerformanceMemberIdentity v-bind="personAvatarProps(namedFeedback ? reviewer.reviewer : null)" :display-name="reviewerName(reviewer)" size="sm" />
              <UiTag v-if="reviewer.reviewer.source_label" class="r360-source-tag" :variant="reviewer.reviewer.source_label === '自愿评估' ? 'yellow' : 'neutral'" size="small">{{ reviewer.reviewer.source_label }}</UiTag>
            </div>
            <div v-if="reviewerMeta(reviewer)" class="r360-card__desc">{{ reviewerMeta(reviewer) }}</div>
          </div>
          <div v-show="isReviewerExpanded(reviewerKey(reviewer))" class="r360-runtime-card__details r360-runtime-content">
            <PerformanceTemplateRenderer v-if="isReviewerExpanded(reviewerKey(reviewer))" mode="readonly" :sections="reviewer.form_schema" :answers="reviewer.answers" />
          </div>
        </article>
      </div>

      <div v-else-if="viewMode === 'card' && !hasRuntimeReviewers" class="r360-card">
        <button type="button" class="r360-card__toggle" :aria-expanded="expanded" :aria-label="expanded ? '收起详情' : '展开详情'" @click="toggleExpanded">
          <svg v-if="expanded" width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M11.22 18.46a1 1 0 0 0 1.56 0l8.305-10.334a1 1 0 0 0-.78-1.626H3.696a1 1 0 0 0-.78 1.626L11.22 18.46Z" fill="currentColor"/></svg>
          <svg v-else width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M18.627 11.22a1 1 0 0 1 0 1.56L8.291 21.084a1 1 0 0 1-1.626-.78V3.696a1 1 0 0 1 1.626-.78l10.335 8.305Z" fill="currentColor"/></svg>
        </button>
        <div class="r360-card__body" role="button" tabindex="0" :aria-expanded="expanded" :aria-label="expanded ? '收起详情' : '展开详情'" @click="toggleExpanded" @keydown.enter.prevent="toggleExpanded" @keydown.space.prevent="toggleExpanded">
          <div class="r360-card__first">
            <UiPersonAvatar class="r360-avatar" :avatar-url="visibleReviewers[0]?.avatarUrl" :fallback-text="visibleReviewers[0]?.fallbackText" />
          </div>
          <div class="r360-card__desc">{{ relationLabel }} | 所属部门 | 系统默认邀请</div>
        </div>
      </div>

      <!-- 表格视图：REA 固定591宽、46px表头、57px人员行，详情作为第二行 -->
      <div v-if="viewMode === 'table' && !emptyRoster" class="r360-table-wrap">
        <table class="r360-table" style="table-layout: fixed;">
          <colgroup><col class="r360-table__expand-col"><col></colgroup>
          <thead><tr><th class="r360-table__expand-cell"></th><th class="r360-table__head-cell">姓名</th></tr></thead>
          <tbody>
            <template v-for="(row, index) in visibleReviewers" :key="row.review ? reviewerKey(row.review) : index">
              <tr class="r360-table__row" role="button" tabindex="0" :aria-expanded="rowExpanded(row)" @click="toggleRow(row)" @keydown.enter.prevent="toggleRow(row)" @keydown.space.prevent="toggleRow(row)">
                <td class="r360-table__expand-cell">
                  <button type="button" class="r360-table__expand-btn" :aria-expanded="rowExpanded(row)" :aria-label="rowExpanded(row) ? '收起详情' : '展开详情'" @click.stop="toggleRow(row)">
                    <svg v-if="rowExpanded(row)" width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M11.22 18.46a1 1 0 0 0 1.56 0l8.305-10.334a1 1 0 0 0-.78-1.626H3.696a1 1 0 0 0-.78 1.626L11.22 18.46Z" fill="currentColor"/></svg>
                    <svg v-else width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M18.627 11.22a1 1 0 0 1 0 1.56L8.291 21.084a1 1 0 0 1-1.626-.78V3.696a1 1 0 0 1 1.626-.78l10.335 8.305Z" fill="currentColor"/></svg>
                  </button>
                </td>
                <td class="r360-table__cell">
                  <div v-if="row.review" class="r360-table__person r360-table__person--runtime">
                    <div class="r360-card__first">
                      <PerformanceMemberIdentity v-bind="personAvatarProps(namedFeedback ? row.review.reviewer : null)" :display-name="row.name" size="sm" />
                      <UiTag v-if="row.source" class="r360-source-tag" :variant="row.source === '自愿评估' ? 'yellow' : 'neutral'" size="small">{{ row.source }}</UiTag>
                    </div>
                    <div v-if="row.sub" class="r360-table__sub">{{ row.sub }}</div>
                  </div>
                  <div v-else class="r360-table__person">
                    <UiPersonAvatar class="r360-table__avatar" :avatar-url="row.avatarUrl" :fallback-text="row.fallbackText" />
                    <div class="r360-table__info"><div class="r360-table__name">{{ row.name }}</div><div v-if="row.sub" class="r360-table__sub">{{ row.sub }}</div></div>
                  </div>
                </td>
              </tr>
              <tr class="r360-table__expanded-row" :class="{ 'is-expanded': rowExpanded(row) }"><td colspan="2"><div v-show="rowExpanded(row)" class="r360-table__details" :class="{ 'r360-runtime-content': row.review }"><template v-if="rowExpanded(row)"><PerformanceTemplateRenderer v-if="row.review" mode="readonly" :sections="row.review.form_schema" :answers="row.review.answers" /><template v-else><div v-for="content in contents" :key="contentKey(content)" class="r360-form__item"><div class="r360-form__review"><div class="r360-form__root"><div class="r360-form__root-title">{{ content.name }}</div><div v-if="contentDescription(content)" class="r360-form__root-description">{{ contentDescription(content) }}</div></div><PerformanceTemplateRenderer mode="readonly" :show-header="false" :sections="sectionsFor(content)" :answers="{}" /></div></div></template></template></div></td></tr>
            </template>
          </tbody>
        </table>
      </div>

      <!-- 表单区：保留 REA 的灰底条目外壳，内部复用普通参考内容的 root 标题与 readonly renderer -->
      <div v-if="!hasRuntimeReviewers && viewMode === 'card'" v-show="expanded" class="r360-form">
        <div v-for="content in contents" :key="contentKey(content)" class="r360-form__item">
          <div class="r360-form__review">
            <div class="r360-form__root">
              <div class="r360-form__root-title">{{ content.name }}</div>
              <div v-if="contentDescription(content)" class="r360-form__root-description">{{ contentDescription(content) }}</div>
            </div>
            <PerformanceTemplateRenderer
              mode="readonly"
              :show-header="false"
              :sections="sectionsFor(content)"
              :answers="{}"
            />
          </div>
        </div>
      </div>
      <div v-if="hasRuntimeReviewers && !runtimeReviewers.length" class="performance-reference-empty" :class="{ 'r360-empty-roster': emptyRoster }">
        <img src="/performance-no-submit.svg" alt="" width="120" height="120">
        <p>{{ emptyRoster ? '暂未提交' : '暂无可查看内容' }}</p>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import UiPersonAvatar from '@/components/ui/UiPersonAvatar.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiTag from '@/components/ui/UiTag.vue'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'
import { personAvatarProps } from '@/components/ui/personAvatar'
/**
 * 参考区「360°反馈」页签预览（REA 实测：360°评估详情视图 + 表格视图切换 + 收起/展开交互）。
 *
 * 360°只拥有自己的统计、筛选和人员卡片外壳；展开后的内容仍然消费来源
 * root/content 与统一 readonly sections，不能在这里伪造固定数量的占位条目。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { PerformanceEvaluateRatio, PerformanceReferenceTab, PerformanceTemplateContent, PerformanceTemplateSection } from '@/api/performance'
import { formatDisplayDateTime } from '@/utils/datetime'
import PerformanceEvaluateRatioPopover from './PerformanceEvaluateRatioPopover.vue'
import PerformanceManageReviewersButton from './PerformanceManageReviewersButton.vue'
import PerformanceManageReviewersDialog from './PerformanceManageReviewersDialog.vue'
import PerformancePopover from './PerformancePopover.vue'
import PerformanceProfileSeparator from './PerformanceProfileSeparator.vue'
import PerformancePromptNotice from './PerformancePromptNotice.vue'
import PerformanceSymbol from './PerformanceSymbol.vue'
import PerformanceWarningFilledIcon from './PerformanceWarningFilledIcon.vue'

import PerformanceTemplateRenderer from './PerformanceTemplateRenderer.vue'

type RuntimeReviewer = NonNullable<PerformanceReferenceTab['reviewers']>[number]
type ReviewerRow = { name: string; sub: string; source?: string; avatarUrl?: string | null; fallbackText?: string | null; review?: RuntimeReviewer }
const reviewerFilterFields = { relation: 'relationship', sequence: 'job_sequence', department: 'department' } as const
type FilterKey = 'dimension' | keyof typeof reviewerFilterFields
const initialFilters = () => ({ dimension: '', relation: '', sequence: '', department: '' })

const props = withDefaults(defineProps<{
  relationLabel?: string
  evaluatedCount?: number
  expectedCount?: number
  relationTotal?: number
  avatarUrl?: string
  tableRows?: ReviewerRow[]
  evaluatedReviewers?: ReviewerRow[]
  contents?: PerformanceTemplateContent[]
  readonlySections?: Record<string, PerformanceTemplateSection[]>
  reviewers?: PerformanceReferenceTab['reviewers']
  evaluateRatio?: PerformanceEvaluateRatio | null
  deadlineAt?: string | null
  managerRosterTaskId?: number
  canRemind?: boolean
  visibility?: PerformanceReferenceTab['visibility']
  detailMode?: PerformanceReferenceTab['detail_mode']
}>(), {
  relationLabel: '直属上级',
  evaluatedCount: 1,
  relationTotal: 1,
  avatarUrl: '',
  tableRows: () => [],
  evaluatedReviewers: () => [],
  contents: () => [],
  readonlySections: () => ({}),
})

const emit = defineEmits<{ remind: [] }>()

/** REA 默认展开态（按钮「收起详情」） */
const expanded = ref(true)
const allFilters: Array<{ key: FilterKey; label: string }> = [
  { key: 'dimension', label: '评估维度' },
  { key: 'relation', label: '员工关系' },
  { key: 'sequence', label: '序列' },
  { key: 'department', label: '所属部门' },
]
const openFilter = ref<FilterKey | null>(null)
const filterRoot = ref<HTMLElement | null>(null)
const evaluatedAnchor = ref<HTMLElement | null>(null)
const relationAnchor = ref<HTMLElement | null>(null)
const evaluatedTooltipOpen = ref(false)
const relationTooltipOpen = ref(false)
const selectedFilters = ref(initialFilters())
const relationRows = ref<ReviewerRow[]>([])
const nameOrder = ref<'asc' | 'desc'>()
const hasRuntimeReviewers = computed(() => props.reviewers !== undefined)
const namedFeedback = computed(() => props.visibility !== 'anonymous' && props.visibility !== 'hidden' && props.detailMode !== 'hidden')
const filters = computed(() => namedFeedback.value ? allFilters : allFilters.slice(0, 1))
const visibleRoster = computed(() => namedFeedback.value && (!props.detailMode || props.detailMode === 'all') && props.evaluateRatio != null)
const emptyRoster = computed(() => visibleRoster.value && props.reviewers?.length === 0 && props.expectedCount === 0 && props.evaluateRatio?.completion === '0/0')
const rosterTaskId = computed(() => visibleRoster.value ? props.managerRosterTaskId : undefined)
const manageOpen = ref(false)
watch(rosterTaskId, () => { manageOpen.value = false })

const deadlinePassed = ref(false)
watch(() => emptyRoster.value ? props.deadlineAt : null, (value, _, onCleanup) => {
  const deadline = Date.parse(value || '')
  deadlinePassed.value = false
  if (!Number.isFinite(deadline)) return
  let timer: ReturnType<typeof setTimeout>
  const update = () => {
    const remaining = deadline - Date.now()
    deadlinePassed.value = remaining <= 0
    if (remaining > 0) timer = setTimeout(update, Math.min(remaining, 2_147_483_647))
  }
  update()
  onCleanup(() => clearTimeout(timer))
}, { immediate: true })
const sourceReviewers = computed(() => (props.visibility === 'hidden' || props.detailMode === 'hidden' ? [] : props.reviewers || []).map(reviewer => ({
  ...reviewer,
  form_schema: reviewer.form_schema.map(section => ({
    ...section,
    fields: section.fields.map(({ previewValue: _previewValue, ...field }) => field),
  })),
})))
function filterOptions(key: FilterKey) {
  const values = key === 'dimension'
    ? sourceReviewers.value.flatMap(reviewer => reviewer.form_schema.map(section => ({ value: section.id, label: section.name || '评价内容' })))
    : sourceReviewers.value.flatMap(reviewer => {
      const value = reviewer.reviewer[reviewerFilterFields[key]]
      return value ? [{ value, label: value }] : []
    })
  return [{ value: '', label: '全部' }, ...Array.from(new Map(values.map(option => [option.value, option])).values())]
}
const runtimeReviewers = computed(() => {
  const values = sourceReviewers.value.filter(entry => !namedFeedback.value || Object.entries(reviewerFilterFields).every(([key, field]) => {
    const value = selectedFilters.value[key as keyof typeof reviewerFilterFields]
    return !value || entry.reviewer[field] === value
  }))
    .map(reviewer => ({ ...reviewer, form_schema: reviewer.form_schema.filter(section => !selectedFilters.value.dimension || section.id === selectedFilters.value.dimension) }))
    .filter(reviewer => reviewer.form_schema.length)
  if (!namedFeedback.value || !nameOrder.value) return values
  const direction = nameOrder.value === 'asc' ? 1 : -1
  return values.sort((a, b) => direction * a.reviewer.display_name.localeCompare(b.reviewer.display_name, 'zh-CN'))
})
function reviewerName({ reviewer }: RuntimeReviewer) { return namedFeedback.value ? reviewer.display_name : '匿名评估人' }
function reviewerMeta({ reviewer }: RuntimeReviewer) {
  return [reviewer.relationship, reviewer.department, namedFeedback.value ? reviewer.job_sequence : null].filter(Boolean).join(' | ')
}
function runtimeRow(reviewer: RuntimeReviewer): ReviewerRow {
  return { name: reviewerName(reviewer), sub: reviewerMeta(reviewer), source: reviewer.reviewer.source_label, ...personAvatarProps(namedFeedback.value ? reviewer.reviewer : null), review: reviewer }
}
const relationGroups = computed(() => {
  if (!namedFeedback.value || !hasRuntimeReviewers.value) return []
  const groups = new Map<string, ReviewerRow[]>()
  const seen = new Set<string>()
  for (const entry of sourceReviewers.value) {
    const label = entry.reviewer.relationship
    const key = entry.reviewer.employee_no || reviewerKey(entry)
    if (!label || seen.has(key)) continue
    seen.add(key)
    if (!groups.has(label)) groups.set(label, [])
    groups.get(label)!.push(runtimeRow(entry))
  }
  return Array.from(groups, ([label, rows]) => ({ label, rows }))
})
function openRelation(event: Event, rows: ReviewerRow[]) {
  relationAnchor.value = event.currentTarget as HTMLElement
  relationRows.value = rows
  relationTooltipOpen.value = true
}
function reviewerKey(reviewer: RuntimeReviewer) { return reviewer.display_key || String(reviewer.task_id) }
const effectiveEvaluatedCount = computed(() => hasRuntimeReviewers.value ? new Set(sourceReviewers.value.map(entry => entry.reviewer.employee_no || reviewerKey(entry))).size : props.evaluatedCount)
const evaluatedProgress = computed(() => props.evaluateRatio?.completion ?? (hasRuntimeReviewers.value && props.expectedCount === undefined ? String(effectiveEvaluatedCount.value) : `${effectiveEvaluatedCount.value}/${props.expectedCount ?? 1}`))
const visibleReviewers = computed<ReviewerRow[]>(() => hasRuntimeReviewers.value ? runtimeReviewers.value.map(runtimeRow) : props.tableRows.length ? props.tableRows : [{ name: '评估人', sub: `${props.relationLabel}  |  所属部门  |  系统默认邀请`, avatarUrl: props.avatarUrl }])
const visibleEvaluatedReviewers = computed<ReviewerRow[]>(() => hasRuntimeReviewers.value ? visibleReviewers.value : props.evaluatedReviewers.length ? props.evaluatedReviewers : visibleReviewers.value.slice(0, props.evaluatedCount))
const collapsedReviewers = ref<string[]>([])
function isReviewerExpanded(taskId: string) { return !collapsedReviewers.value.includes(taskId) }
function toggleReviewer(taskId: string) { collapsedReviewers.value = isReviewerExpanded(taskId) ? [...collapsedReviewers.value, taskId] : collapsedReviewers.value.filter(id => id !== taskId) }
function rowExpanded(row: ReviewerRow) { return row.review ? isReviewerExpanded(reviewerKey(row.review)) : expanded.value }
function toggleRow(row: ReviewerRow) { if (row.review) toggleReviewer(reviewerKey(row.review)); else toggleExpanded() }
const allExpanded = computed(() => hasRuntimeReviewers.value ? runtimeReviewers.value.length > 0 && runtimeReviewers.value.every(reviewer => isReviewerExpanded(reviewerKey(reviewer))) : expanded.value)
watch([() => props.reviewers, namedFeedback], () => {
  collapsedReviewers.value = viewMode.value === 'table' ? sourceReviewers.value.map(reviewerKey) : []
  selectedFilters.value = initialFilters()
  nameOrder.value = undefined
  openFilter.value = null
  relationTooltipOpen.value = false
})
/** 视图模式：card（详情视图）/ table（表格视图），REA 默认详情视图 */
const viewMode = ref<'card' | 'table'>('card')
const viewMenuOpen = ref(false)
const viewRoot = ref<HTMLElement | null>(null)
function toggleExpanded() {
  if (hasRuntimeReviewers.value) {
    const visible = new Set(runtimeReviewers.value.map(reviewerKey))
    collapsedReviewers.value = allExpanded.value
      ? [...new Set([...collapsedReviewers.value, ...visible])]
      : collapsedReviewers.value.filter(key => !visible.has(key))
  } else expanded.value = !expanded.value
}
const popupOptions = '[role="option"], [role="menuitemradio"]'
function focusPopup(event: Event) {
  const wrapper = (event.currentTarget as HTMLElement).parentElement
  void nextTick(() => {
    const option = wrapper?.querySelector<HTMLButtonElement>('[aria-selected="true"], [aria-checked="true"]') || wrapper?.querySelector<HTMLButtonElement>(popupOptions)
    option?.focus()
  })
}
function dismissFilter(key: FilterKey) { if (openFilter.value === key) openFilter.value = null }
function toggleFilter(key: FilterKey, event: Event) {
  openFilter.value = openFilter.value === key && event.type !== 'keydown' ? null : key
  if (openFilter.value) focusPopup(event)
}
function toggleViewMenu(event: Event) {
  viewMenuOpen.value = event.type === 'keydown' || !viewMenuOpen.value
  if (viewMenuOpen.value) focusPopup(event)
}
function navigatePopup(event: KeyboardEvent, close: () => void) {
  const wrapper = event.currentTarget as HTMLElement
  const trigger = wrapper.querySelector<HTMLButtonElement>('[aria-expanded="true"]')
  if (!trigger) return
  if (event.key === 'Escape') {
    event.preventDefault()
    event.stopPropagation()
    close()
    trigger.focus()
    return
  }
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
  const entries = Array.from(wrapper.querySelectorAll<HTMLButtonElement>(popupOptions))
  if (!entries.length) return
  event.preventDefault()
  const index = entries.indexOf(event.target as HTMLButtonElement)
  const next = event.key === 'Home' ? 0 : event.key === 'End' || (index < 0 && event.key === 'ArrowUp') ? entries.length - 1 : (index + (event.key === 'ArrowUp' ? -1 : 1) + entries.length) % entries.length
  entries[next].focus()
}
function closeOnFocusout(event: FocusEvent, close: () => void) {
  if (event.relatedTarget instanceof Node && !(event.currentTarget as HTMLElement).contains(event.relatedTarget)) close()
}
function selectFilter(key: FilterKey, value: string, event: MouseEvent) {
  const trigger = (event.currentTarget as HTMLElement).closest('.r360-head__filter-wrap')?.querySelector<HTMLButtonElement>('.r360-head__filter')
  selectedFilters.value[key] = value
  openFilter.value = null
  trigger?.focus()
}
function closeFilter(event: MouseEvent) {
  if (filterRoot.value && !filterRoot.value.contains(event.target as Node)) openFilter.value = null
  if (viewRoot.value && !viewRoot.value.contains(event.target as Node)) viewMenuOpen.value = false
}
onMounted(() => document.addEventListener('click', closeFilter))
onBeforeUnmount(() => document.removeEventListener('click', closeFilter))
function switchView(mode: 'card' | 'table') {
  viewMode.value = mode
  expanded.value = mode === 'card'
  if (hasRuntimeReviewers.value) collapsedReviewers.value = mode === 'card' ? [] : sourceReviewers.value.map(reviewerKey)
  viewMenuOpen.value = false
  viewRoot.value?.querySelector<HTMLButtonElement>('.r360-tools__btn--view')?.focus()
}
function contentKey(content: PerformanceTemplateContent) {
  return String(content.content_id || content.id || content.name || '')
}
function contentDescription(content: PerformanceTemplateContent) {
  return content.settings?.hideDescription ? '' : content.description || ''
}
function sectionsFor(content: PerformanceTemplateContent) {
  return props.readonlySections[contentKey(content)] || []
}
</script>

<style scoped>
.r360-preview { min-width: 0; color: var(--color-text-primary); font-size: var(--font-size-md); line-height: var(--line-height-base); }
.r360-card-wrap--preview { border-radius: var(--radius-lg); background: var(--color-bg-card); padding: var(--spacing-4) var(--spacing-5); }
.r360-info { display: flex; flex-wrap: wrap; align-items: center; min-height: var(--performance-header-title-line-height); line-height: var(--performance-header-title-line-height); }
.r360-info__label { color: var(--color-text-tertiary); margin-inline-end: var(--spacing-1); }
.r360-info__colon { color: var(--color-text-tertiary); }
.r360-info__num { color: var(--color-primary); }
.r360-info__relation { margin-inline-start: var(--spacing-1); color: var(--color-text-tertiary); white-space: nowrap; }
.r360-info__relation-trigger { border: 0; padding: 0; background: transparent; font: inherit; cursor: pointer; }
.r360-tooltip__stat { white-space: nowrap; }
.r360-tooltip__people { display: flex; flex-direction: column; align-items: flex-start; gap: var(--spacing-2); min-height: var(--performance-member-avatar-size-sm); margin-top: var(--spacing-1); }
.r360-tooltip__person { display: inline-flex; align-items: center; gap: var(--spacing-2); }
.r360-relation-tooltip .r360-tooltip__people { margin-top: 0; }

.r360-head { display: flex; flex-wrap: wrap; align-items: center; gap: var(--spacing-2); margin-top: var(--spacing-4); }
.r360-head__filter-wrap { position: relative; min-width: 0; }
.r360-head__filter {
  height: var(--performance-control-height-compact); padding: var(--spacing-1) var(--spacing-2);
  border: 0; border-radius: var(--radius-md); background: var(--perf-n-100);
  color: var(--color-text-primary); font-weight: var(--font-weight-normal);
}
.r360-head__filter :deep(.performance-button__content) { gap: var(--spacing-1); }
.r360-head__filter:hover:not(:disabled), .r360-head__filter.is-open, .r360-head__filter.is-selected { background: var(--performance-reviewer-360-control-selected); color: var(--color-primary); }
.r360-head__filter svg { display: block; color: currentColor; }
.r360-head__menu { position: absolute; top: calc(100% + var(--spacing-2)); left: 0; z-index: var(--performance-reference-header-z-index); width: max-content; min-width: 100%; max-width: var(--performance-filter-field-width); border-radius: var(--radius-md); background: var(--color-bg-card); box-shadow: var(--performance-reviewer-360-menu-shadow); }
.r360-head__option { display: flex; align-items: center; justify-content: space-between; gap: var(--spacing-2); width: 100%; min-height: var(--performance-control-height-compact); padding: var(--spacing-1) var(--spacing-2); border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--color-text-primary); font: inherit; line-height: var(--performance-input-line-height); text-align: left; cursor: pointer; }
.r360-head__option.performance-button { height: auto; white-space: normal; }
.r360-head__option :deep(.performance-button__content) { display: contents; }
.r360-head__option span { overflow-wrap: anywhere; }
.r360-head__option:hover:not(:disabled), .r360-head__option:focus-visible { background: var(--performance-menu-item-hover-background); }
.r360-head__option:focus-visible { outline: revert; box-shadow: none; }

.r360-tools { display: flex; flex-wrap: wrap; align-items: center; gap: var(--spacing-3); margin-top: var(--spacing-2); }
.r360-tools__spacer { flex: 1; }
.r360-tools__btn { border: 0; border-radius: var(--radius-md); padding: 0 var(--spacing-1); color: var(--color-text-primary); font-weight: var(--font-weight-normal); }
.r360-tools__btn:hover:not(:disabled) { background: var(--performance-interactive-hover-background); }
.r360-icon { display: block; flex: none; }
.r360-icon svg { display: block; }
.r360-tools__btn--view .r360-icon:first-child { margin: 0 4px 0 0; }
.r360-tools__btn--view .r360-icon--end { margin: 0 0 0 4px; }
.r360-tools__btn--view .r360-icon--end svg { color: var(--color-text-tertiary); }
.r360-tools__btn--sort .r360-icon { margin: 0 4px 0 0; }
.r360-view-dropdown { position: relative; }
.r360-tools__btn--view { height: 26px; }
.r360-tools__view-text { display: block; }
.r360-view-menu {
  position: absolute; top: 32px; left: 0; z-index: 30; min-width: 124px;
  box-sizing: border-box; padding: 4px; border-radius: 6px; background: var(--color-bg-card);
  box-shadow: var(--performance-reviewer-360-menu-shadow);
}
.r360-view-menu__item { display: flex; align-items: center; gap: 8px; position: relative; width: 100%; padding: 4px 8px; box-sizing: border-box; border: 0; border-radius: 4px; background: transparent; text-align: left; font-family: inherit; font-size: 14px; line-height: 22px; color: var(--color-text-primary); cursor: pointer; }
.r360-view-menu__item:hover, .r360-view-menu__item:focus-visible { background: var(--performance-reviewer-360-menu-hover); }
.r360-view-menu__item.is-active { color: var(--color-primary); background: var(--performance-reviewer-360-control-selected); }
.r360-view-menu__item > svg:first-child { flex: none; color: currentColor; }
.r360-view-menu__check { margin-inline-start: auto; }
.r360-tools__btn--sort { height: 26px; }
.r360-tools__btn--collapse { height: 28px; }
.r360-collapse-icon { display: block; color: var(--color-text-primary); }

.r360-runtime-card { display: grid; grid-template-columns: var(--performance-member-avatar-size-sm) minmax(0, 1fr); column-gap: var(--spacing-2); }
.r360-runtime-card:first-child { border-top: var(--performance-preview-divider-width) solid var(--perf-n-300); margin-top: var(--spacing-1); }
.r360-runtime-card__main { min-width: 0; padding-block: var(--spacing-4) var(--spacing-2); cursor: pointer; }
.r360-runtime-card__details { grid-column: 1 / -1; min-width: 0; }
.r360-runtime-content { border-radius: var(--radius-md); background: var(--performance-review-readonly-surface); }
.r360-runtime-content :deep(.performance-template-section) { margin: 0 var(--spacing-3); padding: var(--spacing-4) var(--spacing-3); }
.r360-runtime-content :deep(.performance-template-section + .performance-template-section) { border-top: var(--performance-rule-button-border-width) dashed var(--color-line-divider); }
.r360-runtime-content :deep(.template-section-header .performance-assessment-preview-header) { padding: 0; }
.r360-runtime-content :deep(.performance-assessment-preview-header::before) { display: none; }
.r360-runtime-content :deep(.performance-assessment-preview-header h2) { font-size: var(--font-size-md); }
.r360-runtime-content :deep(.rich-answer) { padding: 0; line-height: var(--performance-rich-text-line-height); background: transparent; }
.r360-runtime-card__main .r360-card__first, .r360-table__person--runtime .r360-card__first { gap: var(--performance-member-name-gap-sm); }
.r360-source-tag { flex-shrink: 0; }
.r360-table__person.r360-table__person--runtime { flex-direction: column; align-items: stretch; justify-content: center; }
.r360-table__details.r360-runtime-content { padding: 0; }
.performance-reference-empty { display: flex; min-height: 240px; flex-direction: column; align-items: center; justify-content: center; color: var(--color-text-secondary); }
.r360-deadline { margin-bottom: var(--spacing-3); }
.r360-deadline :deep(.prompt-notice__text) { margin-bottom: 0; }
.r360-info--empty-roster { gap: var(--spacing-1); color: var(--color-text-tertiary); }
.r360-info--empty-roster :deep(.evaluate-ratio-text) { color: inherit; }
.r360-info--empty-roster .r360-info__label { margin-inline-end: 0; }
.r360-info__separator { flex: none; margin-inline: var(--spacing-3); }
.performance-reference-empty.r360-empty-roster {
  min-height: 0;
  padding-block: var(--performance-reviewer-360-empty-spacing);
  gap: var(--spacing-4);
  color: var(--color-text-tertiary);
  font-size: var(--font-size-md);
  line-height: var(--performance-input-line-height);
}
.r360-empty-roster p { margin: 0; }
.r360-tools__btn--collapse:disabled { cursor: default; opacity: .5; }
.r360-card { display: flex; align-items: flex-start; margin-top: 16px; }
.r360-card__toggle {
  display: flex; align-items: center; justify-content: center; flex: none;
  width: 20px; height: 20px; margin-top: 14px; padding: 4px; box-sizing: border-box; border: 0;
  border-radius: 6px; background: transparent; color: var(--color-text-tertiary); cursor: pointer;
}
.r360-card__toggle svg { display: block; width: 12px; height: 12px; }
.r360-avatar {
  flex: none; width: var(--performance-member-avatar-size-sm); height: var(--performance-member-avatar-size-sm);
  background: var(--performance-review-person-avatar-background); color: var(--color-primary); vertical-align: top;
}
.r360-card__body { flex: 1; min-width: 0; padding: 12px 0 4px 8px; cursor: pointer; outline: none; }
.r360-card__body:focus-visible { border-radius: 6px; box-shadow: var(--performance-reviewer-360-focus-ring); }
.r360-card__first { display: flex; align-items: center; min-height: 22px; }
.r360-card__desc { margin-top: 4px; font-size: 12px; line-height: 20px; color: var(--color-text-tertiary); }

/* ---------- 表格视图：REA x=361 w=591；表头46、人员行57、展开列0 ---------- */
.r360-table-wrap { margin-top: 16px; }
.r360-table { width: 100%; border-collapse: collapse; table-layout: fixed; }
.r360-table__expand-col { width: 0; }
.r360-table__expand-cell { position: relative; width: 0; padding: 0; border: 0; text-align: left; vertical-align: middle; }
.r360-table__head-cell {
  height: 46px; padding: 12px; box-sizing: border-box; background: var(--perf-n-100);
  border: 0; font-weight: 500; font-size: 14px; line-height: 22px; color: var(--color-text-tertiary); text-align: left;
}
.r360-table__row { height: 57px; cursor: default; outline: none; }
.r360-table__row td { height: 57px; border: 0; background: transparent; transition: background-color .1s ease-in; }
.r360-table__row:hover td { background: var(--perf-n-200); }
.r360-table__row:focus-visible td { background: var(--perf-n-200); }
.r360-table__cell { height: 57px; padding: 8px 12px; box-sizing: border-box; text-align: left; vertical-align: middle; }
.r360-table__expand-btn {
  position: absolute; z-index: 2; left: 2px; top: 18px; display: inline-flex; align-items: center; justify-content: center;
  width: 20px; height: 20px; padding: 4px; box-sizing: border-box; border: 0; border-radius: 6px;
  background: transparent; color: var(--color-text-tertiary); cursor: pointer;
}
.r360-table__expand-btn svg { display: block; width: 12px; height: 12px; }
.r360-table__person { display: flex; align-items: center; min-width: 0; height: 40px; margin-left: 12px; overflow: hidden; }
.r360-table__avatar {
  flex: none; width: 26px; height: 26px;
  background: var(--perf-n-300); color: var(--perf-n-600); cursor: pointer;
}
.r360-table__info { width: calc(100% - 32px); min-width: 0; margin-left: 12px; }
.r360-table__name { max-width: 300px; font-size: 12px; line-height: 20px; font-weight: 500; color: var(--color-text-primary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.r360-table__sub { font-size: 12px; line-height: 20px; color: var(--color-text-tertiary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.r360-table__expanded-row { height: 0; }
.r360-table__expanded-row > td { height: 0; padding: 0; border: 0; background: transparent; }
.r360-table__expanded-row.is-expanded > td { height: auto; }
.r360-table__details { padding: 0 24px; box-sizing: border-box; border-radius: 6px; background: var(--perf-n-100); }

/* ---------- 表单区：REA 591.3px 灰底，root/item 仍走统一 readonly 内容链 ---------- */
.r360-form { margin-top: 16px; padding: 0 24px; box-sizing: border-box; border-radius: 6px; background: var(--perf-n-100); }
.r360-form__item { padding: 16px 12px; border-bottom: .666667px dashed var(--color-line-divider); box-sizing: border-box; border-radius: 4px 4px 0 0; background: var(--perf-n-100); }
.r360-form__item:last-child { padding-bottom: 12px; border-bottom: 0; border-radius: 4px; }
.r360-form__review { box-sizing: border-box; border-radius: 4px; background: var(--perf-n-100); }
.r360-form__root { margin-bottom: 16px; }
.r360-form__root-title { color: var(--color-text-primary); font-size: 14px; font-weight: 600; line-height: 24px; overflow-wrap: anywhere; }
.r360-form__root-description { margin-top: 2px; color: var(--color-text-tertiary); font-size: 14px; line-height: 22px; white-space: pre-wrap; overflow-wrap: anywhere; }
.r360-form :deep(.performance-template-renderer--readonly) { padding: 0; background: transparent; }
.r360-form :deep(.performance-template-section) { margin-bottom: 0; }
.r360-form :deep(.performance-template-field) { margin-bottom: 16px; }
.r360-form :deep(.performance-template-field:last-child) { margin-bottom: 0; }
.r360-form :deep(.performance-item-title) { font-family: inherit; }
.r360-form :deep(.template-field-label em) { display: none; }
.r360-table__details :deep(.rich-answer) { padding: 0; min-height: 22px; line-height: 22px; }
.r360-table__details :deep(.performance-template-section) { margin-bottom: 0; }
.r360-table__details :deep(.performance-item-title) { font-family: inherit; }
.r360-table__details :deep(.rich-answer), .r360-table__details :deep(.readonly-tag-panel) { background: var(--perf-n-100); }
.r360-form :deep(.rich-answer),
.r360-form :deep(.readonly-tag-panel) { background: var(--perf-n-100); }
</style>
