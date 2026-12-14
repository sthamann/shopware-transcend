// A non-commerce extension. Policy supplies the workspace quota.
export function canPublish(pages: number, reviewed: boolean, quota: number) {
    return reviewed && pages > 0 && pages <= quota;
}
