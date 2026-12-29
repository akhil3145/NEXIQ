# Machine Learning

## Train, validation and test splits

I use a 70/15/15 split. The test set is opened once, at the very end. Tuning against the test set leaks information and makes the score look better than it is.

## Overfitting

Training loss keeps falling while validation loss rises. Things to try, in this order: more data, stronger regularization, a smaller model, early stopping with a patience of 5 epochs.

## Bias and variance

High bias means the model is too simple and underfits. High variance means it memorizes noise and overfits. Learning curves show which problem you have.

## Choosing a metric

Accuracy is misleading on imbalanced data. For rare positives, look at precision, recall and the precision-recall curve. For fraud detection I start from recall, because a missed case costs more than a false alarm.
