def normalize_page(page, page_size):
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    return page, page_size


def paginate_queryset(queryset, page, page_size):
    page, page_size = normalize_page(page, page_size)
    total = queryset.count()
    start = (page - 1) * page_size
    return list(queryset[start : start + page_size]), total, page, page_size


def paginate_list(items, page, page_size):
    page, page_size = normalize_page(page, page_size)
    total = len(items)
    start = (page - 1) * page_size
    return items[start : start + page_size], total, page, page_size
