; ============================================================================
; NES-Dev-Station — стартовый код игры.
; Движок вызывает: GameInit (один раз при старте) и GameUpdate (каждый кадр).
;
; В проекте есть персонаж «hero» (16x16, 2 кадра). Конструктор сам собирает
; его таблицы в DATA: CharCount, CharTable, Char_hero_0, Char_hero_1.
; Рисуем героя спрайтами процедурой движка draw_character (см. nes.inc).
; ============================================================================

.segment "CODE"

player_x   = $80        ; экранный X героя (левый верхний угол)
player_y   = $81        ; экранный Y героя
anim_frame = $82        ; номер кадра анимации

GameInit:
    lda #120            ; ставим героя под надписью SPRITE:
    sta player_x
    lda #148
    sta player_y
    lda #$00
    sta anim_frame
    jsr draw_player
    rts

GameUpdate:
    inc player_x        ; двигаем героя вправо на 1 пиксель за кадр
    lda frame_count     ; каждые 8 кадров — следующий кадр анимации
    lsr a
    lsr a
    lsr a
    sta anim_frame
    jsr draw_player
    rts

; Нарисовать героя (персонаж 0) в слотах OAM, начиная с нулевого.
draw_player:
    lda #CharCount
    beq @done           ; в проекте нет персонажей — рисовать нечего
    lda player_x
    sta ms_x
    lda player_y
    sta ms_y
    lda #$00
    sta ms_slot         ; первый слот OAM
    lda anim_frame
    sta ms_frame        ; draw_character сам возьмёт кадр по модулю
    lda #$00            ; персонаж 0 — hero
    jsr draw_character
@done:
    rts
