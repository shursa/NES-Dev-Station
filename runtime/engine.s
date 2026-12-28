; ============================================================================
; NES-Dev-Station — engine.s: ядро движка (шаг 1).
;
; Контракт с кодом игры:
;   GameInit   — вызывается один раз после загрузки ассетов в PPU
;                (NMI и рендеринг ещё выключены; можно менять OAM_BUF,
;                scroll_x/scroll_y, ppu_ctrl_val, ppu_mask_val).
;   GameUpdate — вызывается каждый кадр сразу после NMI (кадр уже отрисован,
;                идёт vblank). Здесь игра обновляет OAM_BUF, scroll и логику.
;
; Ассеты (генерируются сборщиком, сегмент DATA):
;   PaletteData     32 байта   палитра $3F00-$3F1F
;   BgTilesData     4096 байт  CHR: 256 фоновых тайлов -> PPU $0000
;   SpriteTilesData 4096 байт  CHR: 256 спрайтовых тайлов -> PPU $1000
;   NametableData   1024 байта nametable -> PPU $2000
;   CharTable, CharCount, Char_<имя>_<кадр>  персонажи (см. characters_to_asm)
; ============================================================================

.include "nes.inc"

.segment "CODE"

; ----------------------------------------------------------------------------
; reset — точка входа после включения/сброса консоли.
; Последовательность инициализации по рекомендациям NESdev.
; ----------------------------------------------------------------------------
reset:
    sei                 ; запрет IRQ
    cld                 ; без десятичной арифметики
    ldx #$40
    stx JOY2            ; запрет IRQ кадров APU
    ldx #$FF
    txs                 ; стек: $01FF
    inx                 ; X = 0
    stx PPUCTRL         ; NMI выключен
    stx PPUMASK         ; рендеринг выключен
    stx $4010           ; запрет DMC IRQ
    bit PPUSTATUS       ; сброс флага vblank и защёлки записи

@vblank1:
    bit PPUSTATUS       ; ждём первый vblank (прогрев PPU)
    bpl @vblank1

    ; ---- очистка RAM $0000-$07FF ----
    lda #$00
@clear_ram:
    sta $0000,x
    sta $0100,x
    sta $0200,x
    sta $0300,x
    sta $0400,x
    sta $0500,x
    sta $0600,x
    sta $0700,x
    inx
    bne @clear_ram

@vblank2:
    bit PPUSTATUS       ; ждём второй vblank
    bpl @vblank2

    ; ---- прячем все спрайты: Y = $FE (за нижней границей экрана) ----
    lda #$FE
@hide_sprites:
    sta OAM_BUF,x       ; X = 0, 4, 8, ... 252
    inx
    inx
    inx
    inx
    bne @hide_sprites

    ; ---- загрузка палитры ($3F00, 32 байта) ----
    bit PPUSTATUS
    lda #$3F
    sta PPUADDR
    lda #$00
    sta PPUADDR
    ldx #$00
@palette:
    lda PaletteData,x
    sta PPUDATA
    inx
    cpx #32
    bne @palette

    ; ---- фоновая таблица шаблонов: 4096 байт -> PPU $0000 ----
    lda #$00
    sta PPUADDR
    sta PPUADDR
    lda #<BgTilesData
    sta ptr_lo
    lda #>BgTilesData
    sta ptr_hi
    ldx #16             ; 16 страниц по 256 байт
    jsr upload_ppu_pages

    ; ---- спрайтовая таблица шаблонов: 4096 байт -> PPU $1000 ----
    lda #$10
    sta PPUADDR
    lda #$00
    sta PPUADDR
    lda #<SpriteTilesData
    sta ptr_lo
    lda #>SpriteTilesData
    sta ptr_hi
    ldx #16
    jsr upload_ppu_pages

    ; ---- nametable: 1024 байта -> PPU $2000 ----
    lda #$20
    sta PPUADDR
    lda #$00
    sta PPUADDR
    lda #<NametableData
    sta ptr_lo
    lda #>NametableData
    sta ptr_hi
    ldx #4              ; 4 страницы по 256 байт
    jsr upload_ppu_pages

    ; ---- значения PPU по умолчанию (игра может изменить их в GameInit) ----
    lda #(CTRL_NMI | CTRL_SPR_1000)
    sta ppu_ctrl_val
    lda #(MASK_SHOW_BG | MASK_SHOW_SPR | MASK_BG_LEFT | MASK_SPR_LEFT)
    sta ppu_mask_val
    ; scroll_x = scroll_y = 0 — RAM уже очищена

    jsr GameInit        ; настройка игры (рендеринг ещё выключен)

@vblank3:
    bit PPUSTATUS       ; включаем рендеринг и NMI в начале vblank
    bpl @vblank3
    lda scroll_x
    sta PPUSCROLL
    lda scroll_y
    sta PPUSCROLL
    lda ppu_ctrl_val
    sta PPUCTRL
    lda ppu_mask_val
    sta PPUMASK

; ----------------------------------------------------------------------------
; Главный цикл: ждём кадр -> обновляем игру -> повторяем.
; ----------------------------------------------------------------------------
main_loop:
    jsr wait_frame
    jsr GameUpdate
    jmp main_loop

; ----------------------------------------------------------------------------
; wait_frame — возвращает управление в начале следующего кадра (после NMI).
; Не использует A/X/Y. Безопасно при NMI в любой момент ожидания.
; ----------------------------------------------------------------------------
wait_frame:
    lda frame_count
@wait:
    cmp frame_count
    beq @wait
    rts

; ----------------------------------------------------------------------------
; upload_ppu_pages — копирует X страниц по 256 байт из (ptr_lo) в PPUDATA.
; Вход: ptr_lo/ptr_hi — адрес источника, X — число страниц (1..255),
;       адрес назначения уже записан в PPUADDR. Рендеринг должен быть выключен.
; ----------------------------------------------------------------------------
upload_ppu_pages:
    ldy #$00
@byte:
    lda (ptr_lo),y
    sta PPUDATA
    iny
    bne @byte
    inc ptr_hi
    dex
    bne @byte
    rts

; ----------------------------------------------------------------------------
; NMI — начало vblank. Копируем спрайты через DMA и применяем регистры PPU.
; ----------------------------------------------------------------------------
nmi:
    pha
    txa
    pha
    tya
    pha

    lda #$00
    sta OAMADDR         ; DMA всегда пишет OAM с нулевого адреса
    lda #>OAM_BUF
    sta OAMDMA          ; 256 байт OAM_BUF -> OAM (513 тактов)

    bit PPUSTATUS       ; сброс защёлки w (чтение статуса)
    lda scroll_x
    sta PPUSCROLL
    lda scroll_y
    sta PPUSCROLL
    lda ppu_ctrl_val
    sta PPUCTRL
    lda ppu_mask_val
    sta PPUMASK

    inc frame_count
    lda #$01
    sta nmi_flag

    pla
    tay
    pla
    tax
    pla
    rti

; ----------------------------------------------------------------------------
; IRQ — не используется (все источники IRQ выключены при старте).
; ----------------------------------------------------------------------------
irq:
    rti

; ----------------------------------------------------------------------------
; draw_metasprite — рисует метаспрайт (кадр персонажа) в буфер OAM_BUF.
; Вход: ptr_lo/ptr_hi — адрес таблицы кадра: первый байт N — число спрайтов,
;          далее N записей по 4 байта: dy, tile, attr, dx
;          (смещения от левого верхнего угла персонажа, тайл, атрибуты, X);
;        ms_x, ms_y — экранные координаты персонажа (левый верхний угол);
;        ms_slot — номер первого слота OAM (0..63, каждый спрайт — 4 байта).
; Выход: спрайты записаны в OAM_BUF. Портит A, X, Y, ptr, ms_count.
; ----------------------------------------------------------------------------
draw_metasprite:
    lda ms_slot
    asl a
    asl a
    tax                 ; X = смещение в OAM_BUF (слот * 4)
    ldy #$00
    lda (ptr_lo),y      ; число спрайтов в кадре
    sta ms_count
    beq @done
    iny                 ; Y = 1 — первая запись таблицы (dy)
@loop:
    lda (ptr_lo),y      ; dy
    clc
    adc ms_y
    sec
    sbc #$01            ; OAM хранит Y-1 (спрайт выводится на строке OAM_Y+1)
    sta OAM_BUF,x
    inx
    iny
    lda (ptr_lo),y      ; tile
    sta OAM_BUF,x
    inx
    iny
    lda (ptr_lo),y      ; attr: палитра 0..3 (+ $40 — отражение по X, $80 — по Y)
    sta OAM_BUF,x
    inx
    iny
    lda (ptr_lo),y      ; dx
    clc
    adc ms_x
    sta OAM_BUF,x
    inx
    iny
    dec ms_count
    bne @loop
@done:
    rts

; ----------------------------------------------------------------------------
; draw_character — рисует кадр персонажа из таблицы CharTable (её генерирует
; конструктор по вкладке «Персонажи»).
; Вход: A — номер персонажа (0..CharCount-1);
;        ms_frame — номер кадра (если кадров меньше — берётся по модулю);
;        ms_x, ms_y, ms_slot — как у draw_metasprite.
; Выход: спрайты персонажа записаны в OAM_BUF. Портит A, X, Y, ptr, ms_count.
; ----------------------------------------------------------------------------
draw_character:
    asl a
    tay
    lda CharTable,y         ; младший байт адреса описания персонажа
    sta ptr_lo
    lda CharTable+1,y       ; старший байт
    sta ptr_hi
    ldy #$00
    lda (ptr_lo),y          ; число кадров у персонажа (всегда >= 1)
    sta ms_count
    lda ms_frame
@wrap:
    cmp ms_count
    bcc @frame_ok
    sec
    sbc ms_count
    bcs @wrap
@frame_ok:
    asl a
    tay
    iny                     ; пропускаем байт «число кадров»
    lda (ptr_lo),y          ; младший байт адреса таблицы кадра
    tax
    iny
    lda (ptr_lo),y          ; старший байт
    sta ptr_hi
    stx ptr_lo
    jmp draw_metasprite

; ----------------------------------------------------------------------------
; Векторы процессора (сегмент VECTORS: $FFFA-$FFFF).
; ----------------------------------------------------------------------------
.segment "VECTORS"
    .word nmi           ; $FFFA: NMI
    .word reset         ; $FFFC: RESET
    .word irq           ; $FFFE: IRQ/BRK
