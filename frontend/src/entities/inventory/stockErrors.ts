export function getStockErrorMessage(code?: string | null) {
  switch (code) {
    case 'OUT_OF_STOCK':
      return 'На складе недостаточно доступного товара для резерва.';
    case 'STOCK_CONFLICT':
      return 'Остатки изменились во время операции. Обновите данные и проверьте остатки.';
    case 'UNMAPPED_PRODUCT':
      return 'Для одной или нескольких позиций заказа не найден товар в каталоге.';
    case 'EMPTY_ORDER':
      return 'В заказе нет позиций для резервирования.';
    case 'INVALID_ORDER_QUANTITY':
      return 'В одной или нескольких позициях заказа указано недопустимое количество.';
    case 'UNSUPPORTED_ORDER_STATUS':
      return 'Текущий статус заказа не позволяет зарезервировать товар.';
  }
}
