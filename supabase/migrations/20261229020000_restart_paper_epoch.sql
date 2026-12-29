-- Close the current trend paper book and start the next evaluation at the following UTC open.
UPDATE exec_paper_epochs
SET started_at = NULL,
    requested_at = NOW()
WHERE strategy = 'crypto_tsmom_daily';
