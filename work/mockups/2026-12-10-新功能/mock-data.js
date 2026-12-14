/* WAMX 样张 · 假数据（不连后端，纯静态） */
window.DATA = {
  music: [
    { id: 1, name: '夏日轻快', dur: '02:31', durSec: 151, size: '2.4 MB', tags: ['轻快', '带货'] },
    { id: 2, name: '城市夜景', dur: '01:12', durSec: 72, size: '1.1 MB', tags: ['舒缓'] },
    { id: 3, name: '节奏卡点', dur: '01:45', durSec: 105, size: '1.7 MB', tags: ['卡点', '带货'] },
    { id: 4, name: '温柔女声', dur: '02:10', durSec: 130, size: '2.0 MB', tags: ['女声', '舒缓'] }
  ],
  musicTags: [
    { name: '全部音乐', n: 4 },
    { name: '轻快', n: 1 },
    { name: '舒缓', n: 2 },
    { name: '卡点', n: 1 },
    { name: '女声', n: 1 }
  ],
  frameworks: [
    { name: '收纳盒口播', slots: 5, cands: 7, count: 6, mode: '固定组' },
    { name: 'M3测试框架', slots: 6, cands: 33, count: 6, mode: '轮换' }
  ],
  /* 任务第一步的队列行（沿用现有任务行语言） */
  queue: [
    { name: 'M3差异化验证v3', status: '已出片', meta: '随机 · 9:16 · 4 条成片', pct: 100, result: '4/4' },
    { name: '最终验证任务', status: '已出片', meta: '固定组 · 9:16 · 9 条成片', pct: 100, result: '9/9' },
    { name: '冒烟测试任务', status: '失败', meta: '固定组/轮换 · 9:16 · 0 条成片', pct: 0, fail: '任务异常终止：候选为空' }
  ],
  /* 片段 BGM 的候选片段（本任务涉及） */
  clips: [
    { id: 'c1', name: '视频节点 1 (14) #000', from: '收纳盒口播 · 槽位 1', dur: '0:10' },
    { id: 'c2', name: 'sample_source #001', from: '收纳盒口播 · 槽位 2', dur: '0:06' },
    { id: 'c3', name: '样品抬手特写 #002', from: 'M3测试框架 · 槽位 1', dur: '0:08' },
    { id: 'c4', name: '口播收尾 #000', from: 'M3测试框架 · 槽位 3', dur: '0:05' }
  ],
  /* 包装各分区的默认值 / 状态（摘要卡与分区导航共用） */
  pack: {
    sections: [
      { key: 'spec', name: '输出规格', state: '默认' },
      { key: 'visual', name: '画面', state: '默认' },
      { key: 'audio', name: '音频 BGM', state: '已设置' },
      { key: 'subtitle', name: '字幕', state: '已设置' },
      { key: 'package', name: '包装', state: '默认' }
    ],
    summary: [
      { k: '命名', v: '收纳盒口播_01_9x16.mp4', mono: true },
      { k: 'BGM', v: '夏日轻快 · 全局' },
      { k: '字幕', v: '遮挡 开 · 生成 关' },
      { k: '水印', v: '有 · 右下' },
      { k: '片尾', v: '有 · 3s' }
    ]
  },
  subtitleSample: '今天给大家推荐一款特别好用的收纳盒，颜值高、容量大。',
  naming: [
    { key: 'default', label: '默认（框架_序号_比例）' },
    { key: 'date', label: '带日期（框架_序号_比例_日期）' },
    { key: 'simple', label: '简洁（序号_比例）' },
    { key: 'custom', label: '自定义模板' }
  ]
};
